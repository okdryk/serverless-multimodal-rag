import boto3
import faiss
import numpy as np
import os
import json
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass
from aws_lambda_powertools import Logger
from botocore.exceptions import ClientError

# 設定クラス


@dataclass
class Config:
    region: str
    bucket: str
    task_status_table: str
    score_threshold: float
    search_k: int
    ef_search: int
    jst_offset: int
    ttl_seconds: int

    @classmethod
    def from_env(cls) -> 'Config':
        return cls(
            region=os.environ.get('REGION', ''),
            bucket=os.environ.get('BUCKET', ''),
            task_status_table=os.environ.get('TASK_STATUS_TABLE', ''),
            score_threshold=float(os.environ.get('SCORE_THRESHOLD', '0.1')),
            search_k=int(os.environ.get('SEARCH_K', '5')),
            ef_search=int(os.environ.get('EF_SEARCH', '64')),
            jst_offset=9,
            ttl_seconds=int(os.environ.get('TTL_SECONDS', '21600'))
        )


@dataclass
class SearchTask:
    user_id: str
    folder_id: str
    subfolder_path: str
    file_name: str
    query_vector: List[float]
    group_id: str
    task_id: str

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'SearchTask':
        required_fields = ['userId', 'folderId', 'subfolderPath',
                           'fileName', 'queryVector', 'groupId', 'taskId']
        missing_fields = [
            field for field in required_fields if field not in data]
        if missing_fields:
            raise ValueError(f"Missing required fields: {missing_fields}")

        return cls(
            user_id=data['userId'],
            folder_id=data['folderId'],
            subfolder_path=data['subfolderPath'],
            file_name=data['fileName'],
            query_vector=data['queryVector'],
            group_id=data['groupId'],
            task_id=data['taskId']
        )


@dataclass
class SearchResult:
    index: int
    score: float


class FAISSSearchService:
    def __init__(self, config: Config, logger: Logger):
        self.config = config
        self.logger = logger
        self.s3 = boto3.client('s3')
        self.ddb = boto3.client('dynamodb', region_name=self.config.region)

    def download_and_load_index(self, s3_key: str, local_path: str) -> faiss.Index:
        """S3からFAISSインデックスをダウンロードして読み込む"""
        try:
            self.logger.info(f"Downloading index from S3: {s3_key}")
            self.s3.download_file(self.config.bucket, s3_key, local_path)

            self.logger.info(f"Loading FAISS index from: {local_path}")
            index = faiss.read_index(local_path)

            # HNSWパラメータの設定
            if hasattr(index, 'hnsw'):
                index.hnsw.efSearch = self.config.ef_search
                self.logger.info(f"Set efSearch to {self.config.ef_search}")

            return index

        except ClientError as e:
            error_code = e.response['Error']['Code']
            if error_code == 'NoSuchKey':
                self.logger.error(f"Index file not found in S3: {s3_key}")
                raise FileNotFoundError(f"Index file not found: {s3_key}")
            else:
                self.logger.error(f"S3 error downloading {s3_key}: {e}")
                raise
        except Exception as e:
            self.logger.exception(
                f"Failed to download or load FAISS index: {s3_key}")
            raise

    def normalize_vector(self, vector: np.ndarray) -> np.ndarray:
        """ベクトルを正規化する"""
        norm = np.linalg.norm(vector)
        if norm == 0:
            self.logger.warning("Zero vector detected, returning as is")
            return vector
        return vector / norm

    def search_similar_vectors(self, index: faiss.Index, query_vector: np.ndarray) -> List[SearchResult]:
        """類似ベクトル検索を実行する"""
        try:
            # ベクトルの前処理
            query_vector = np.array(query_vector, dtype=np.float32)
            query_vector = self.normalize_vector(query_vector)
            query_vector = query_vector.reshape(1, -1)  # (1, dim)に変換

            self.logger.info(
                f"Searching for top {self.config.search_k} similar vectors")
            scores, indices = index.search(query_vector, self.config.search_k)

            results = []
            for i in range(self.config.search_k):
                score = float(scores[0][i])
                idx = int(indices[0][i])

                # 無効なインデックスをスキップ
                if idx == -1:
                    continue

                # スコア閾値でフィルタリング
                if score >= self.config.score_threshold:
                    results.append(SearchResult(index=idx, score=score))

            self.logger.info(
                f"Found {len(results)} results above threshold {self.config.score_threshold}")
            return results

        except Exception as e:
            self.logger.exception("Failed to perform similarity search")
            raise

    def update_task_status(self, task: SearchTask, status: str, results: List[SearchResult]) -> None:
        """DynamoDBにタスクステータスを更新する"""
        try:
            jst = timezone(timedelta(hours=self.config.jst_offset))
            now_dt = datetime.now(jst)
            timestamp = now_dt.isoformat()
            now_unix = int(now_dt.timestamp())

            item = {
                'PK': {'S': f'SEARCH#{task.group_id}'},
                'SK': {'S': task.task_id},
                'status': {'S': status},
                'fileName': {'S': task.file_name},
                'subfolderPath': {'S': task.subfolder_path},
                'results': {
                    'L': [
                        {'M': {
                            'index': {'N': str(result.index)},
                            'score': {'N': str(result.score)},
                        }}
                        for result in results
                    ]
                },
                'updatedAt': {'S': timestamp},
                'ttl': {'N': str(now_unix + self.config.ttl_seconds)}
            }

            self.logger.info(
                f"Updating task status: {task.task_id} -> {status}")
            self.ddb.put_item(
                TableName=self.config.task_status_table, Item=item)

        except Exception as e:
            self.logger.exception(
                f"Failed to update task status for {task.task_id}")
            raise

    def process_search_task(self, task: SearchTask) -> None:
        """検索タスクを処理する"""
        try:
            self.logger.info(f"Processing search task: {task.task_id}")

            # S3パスの構築
            s3_index_key = f'users/{task.user_id}/{task.folder_id}/indexes/{task.subfolder_path}{task.file_name}.index'
            local_index_path = f'/tmp/{task.file_name}_{task.task_id}.index'

            # インデックスのダウンロードと読み込み
            index = self.download_and_load_index(
                s3_index_key, local_index_path)

            # 類似検索の実行
            results = self.search_similar_vectors(index, task.query_vector)

            # ステータス更新
            self.update_task_status(task, "DONE", results)

            # 一時ファイルのクリーンアップ
            try:
                os.remove(local_index_path)
                self.logger.info(
                    f"Cleaned up temporary file: {local_index_path}")
            except OSError as e:
                self.logger.warning(
                    f"Failed to remove temporary file {local_index_path}: {e}")

        except Exception as e:
            self.logger.exception(
                f"Error processing search task {task.task_id}")
            # エラー時もステータスを更新
            try:
                self.update_task_status(task, "FAILED", [])
            except Exception as update_error:
                self.logger.exception(
                    f"Failed to update error status for {task.task_id}: {update_error}")
            raise


def parse_sqs_record(record: Dict[str, Any], logger: Logger) -> Optional[SearchTask]:
    """SQSレコードからSearchTaskを解析する"""
    try:
        body = record.get("body")
        if isinstance(body, str):
            task_data = json.loads(body)
        else:
            task_data = body

        return SearchTask.from_dict(task_data)

    except (json.JSONDecodeError, ValueError, KeyError) as e:
        logger.error(f"Failed to parse SQS record: {e}, record: {record}")
        return None
    except Exception as e:
        logger.exception(f"Unexpected error parsing SQS record: {record}")
        return None


# グローバル変数の初期化
logger = Logger()
config = Config.from_env()
search_service = FAISSSearchService(config, logger)


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """Lambda関数のメインハンドラー"""
    processed_count = 0
    error_count = 0

    try:
        records = event.get("Records", [])
        logger.info(f"Processing {len(records)} SQS records")

        for record in records:
            try:
                task = parse_sqs_record(record, logger)
                if task is None:
                    error_count += 1
                    continue

                search_service.process_search_task(task)
                processed_count += 1

            except Exception as e:
                logger.exception(f"Failed to process record: {record}")
                error_count += 1

        logger.info(
            f"Processing complete. Processed: {processed_count}, Errors: {error_count}")

        return {
            "statusCode": 200,
            "body": json.dumps({
                "message": "Search Index processing completed",
                "processed": processed_count,
                "errors": error_count
            })
        }

    except Exception as e:
        logger.exception("Critical error in lambda_handler")
        return {
            "statusCode": 500,
            "body": json.dumps({
                "message": "Internal server error",
                "error": str(e)
            })
        }
