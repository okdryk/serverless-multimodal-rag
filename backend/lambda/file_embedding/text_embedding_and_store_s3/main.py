import boto3
import json
import os
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Any, Optional
from aws_lambda_powertools import Logger
from botocore.exceptions import ClientError, BotoCoreError
from datetime import datetime, timezone, timedelta

# 環境変数の取得と検証
REGION = os.environ.get('REGION')
MODEL_ID = os.environ.get('MODEL_ID')
BUCKET = os.environ.get('BUCKET')
TASK_STATUS_TABLE = os.environ.get('TASK_STATUS_TABLE')
TTL_SECONDS = int(os.environ.get('TTL_SECONDS', '21600'))

if not all([MODEL_ID, BUCKET, TASK_STATUS_TABLE]):
    raise ValueError("Required environment variables are missing")

# AWSクライアントの初期化
bedrock_runtime = boto3.client('bedrock-runtime', region_name=REGION)
s3_client = boto3.client('s3')
ddb = boto3.client('dynamodb', region_name=REGION)
logger = Logger()

# 定数
JST = timezone(timedelta(hours=9))
MAX_RETRIES = 3
BACKOFF_MULTIPLIER = 2


class EmbeddingError(Exception):
    """埋め込み処理に関するカスタム例外"""
    pass


class StorageError(Exception):
    """ストレージ処理に関するカスタム例外"""
    pass


def validate_task_data(task: Dict[str, Any]) -> None:
    """タスクデータの必須フィールドを検証"""
    required_fields = [
        'text', 'groupId', 'taskId', 'userId',
        'folderId', 'fileName', 'index', 'type'
    ]

    missing_fields = [
        field for field in required_fields
        if field not in task or task[field] is None
    ]
    if missing_fields:
        raise ValueError(f"Missing required fields: {missing_fields}")


def embed_text(text: str) -> List[float]:
    """Bedrock でテキストをベクトル化（リトライ機能付き）"""
    if not text or not text.strip():
        raise EmbeddingError("Text cannot be empty")

    body = json.dumps({"inputText": text.strip()})

    for attempt in range(MAX_RETRIES):
        try:
            response = bedrock_runtime.invoke_model(
                modelId=MODEL_ID,
                body=body,
                contentType='application/json',
                accept='application/json'
            )

            result = json.loads(response['body'].read())

            if 'embedding' not in result:
                raise EmbeddingError("No embedding found in response")

            return result['embedding']

        except (ClientError, BotoCoreError) as e:
            logger.warning(f"Embedding attempt {attempt + 1} failed: {str(e)}")
            if attempt == MAX_RETRIES - 1:
                raise EmbeddingError(
                    f"Failed to embed text after {MAX_RETRIES} attempts: {str(e)}")
        except json.JSONDecodeError as e:
            raise EmbeddingError(
                f"Failed to parse embedding response: {str(e)}")


def generate_s3_key(task: Dict[str, Any]) -> str:
    """S3キーを生成"""
    subfolder_path = task.get('subfolderPath', '')
    # パスの正規化
    if subfolder_path and not subfolder_path.endswith('/'):
        subfolder_path += '/'

    return (f"users/{task['userId']}/{task['folderId']}/embeddings/"
            f"{subfolder_path}{task['fileName']}/chunk{task['index']}.json")


def save_to_s3(bucket: str, key: str, data: Dict[str, Any]) -> None:
    """埋め込み結果を S3 に保存（リトライ機能付き）"""
    try:
        json_data = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    except (TypeError, ValueError) as e:
        raise StorageError(f"Failed to serialize data to JSON: {str(e)}")

    for attempt in range(MAX_RETRIES):
        try:
            s3_client.put_object(
                Bucket=bucket,
                Key=key,
                Body=json_data,
                ContentType='application/json',
                ServerSideEncryption='AES256'  # 暗号化を追加
            )
            logger.info(f"Successfully saved to S3: {key}")
            return

        except (ClientError, BotoCoreError) as e:
            logger.warning(f"S3 save attempt {attempt + 1} failed: {str(e)}")
            if attempt == MAX_RETRIES - 1:
                raise StorageError(
                    f"Failed to save to S3 after {MAX_RETRIES} attempts: {str(e)}")


def update_task_status(group_id: str, task_id: str, status: str, error_message: Optional[str] = None) -> None:
    """DynamoDB にステータスを記録（リトライ機能付き）"""
    JST = timezone(timedelta(hours=+9))
    now_dt = datetime.now(JST)
    timestamp = now_dt.isoformat()
    now_unix = int(now_dt.timestamp())

    item = {
        'PK': {'S': f'EMBEDDING#{group_id}'},
        'SK': {'S': task_id},
        'status': {'S': status},
        'updatedAt': {'S': timestamp},
        'ttl': {'N': str(now_unix + TTL_SECONDS)}
    }

    if error_message:
        item['errorMessage'] = {'S': error_message}

    for attempt in range(MAX_RETRIES):
        try:
            ddb.put_item(TableName=TASK_STATUS_TABLE, Item=item)
            logger.info(
                f"Status updated: EMBEDDING#{group_id}/{task_id} -> {status}")
            return

        except (ClientError, BotoCoreError) as e:
            logger.warning(
                f"DynamoDB update attempt {attempt + 1} failed: {str(e)}")
            if attempt == MAX_RETRIES - 1:
                logger.error(
                    f"Failed to update task status after {MAX_RETRIES} attempts: {str(e)}")


def process_single_task(task: Dict[str, Any]) -> None:
    """単一タスクの処理"""
    task_id = task.get('taskId', 'unknown')
    group_id = task.get('groupId', 'unknown')

    try:
        # データ検証
        validate_task_data(task)

        # テキスト埋め込み
        text = task['text']
        embedding = embed_text(text)

        # S3保存用データの準備
        s3_key = generate_s3_key(task)

        metadata = {
            "groupId": group_id,
            "taskId": task_id,
            "userId": task["userId"],
            "folderId": task["folderId"],
            "folderName": task.get("folderName", ""),
            "subfolderPath": task.get("subfolderPath", ""),
            "fileName": task["fileName"],
            "index": task["index"],
            "type": task.get("type", "text"),  # ファイルチャンキングした文章か、画像説明文かを表す
            "s3ObjectKey": task.get("s3ObjectKey", ""),
            "s3ImageObjectKey": task.get("s3ImageObjectKey", ""),
            "createdAt": datetime.now(JST).isoformat()
        }

        embedding_data = {
            "text": text,
            "embedding": embedding,
            "metadata": metadata
        }

        # S3に保存
        save_to_s3(BUCKET, s3_key, embedding_data)

        # ステータス更新
        update_task_status(group_id, task_id, "DONE")

        logger.info(f"Successfully processed task: {task_id}")

    except (EmbeddingError, StorageError, ValueError) as e:
        error_msg = f"Task processing failed: {str(e)}"
        logger.error(f"Task {task_id}: {error_msg}")
        update_task_status(group_id, task_id, "FAILED", error_msg)
        raise
    except Exception as e:
        error_msg = f"Unexpected error: {str(e)}"
        logger.error(f"Task {task_id}: {error_msg}")
        update_task_status(group_id, task_id, "FAILED", error_msg)
        raise


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """Lambda メインハンドラー"""
    processed_count = 0
    failed_count = 0

    records = event.get("Records", [])
    if not records:
        logger.info("No records to process")
        return {"statusCode": 200, "body": json.dumps("No records to process")}

    logger.info(f"Processing {len(records)} records")

    for record in records:
        try:
            # メッセージボディの解析
            body = record.get("body")
            if isinstance(body, str):
                task = json.loads(body)
            elif isinstance(body, dict):
                task = body
            else:
                logger.error(f"Invalid message body format: {type(body)}")
                failed_count += 1
                continue

            # タスク処理
            process_single_task(task)
            processed_count += 1

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse message body: {str(e)}")
            failed_count += 1
        except Exception as e:
            logger.error(f"Failed to process record: {str(e)}")
            failed_count += 1

    # 結果サマリー
    result_message = f"Processed: {processed_count}, Failed: {failed_count}"
    logger.info(result_message)

    return {
        "statusCode": 200,
        "body": json.dumps({
            "message": "Processing completed",
            "processed": processed_count,
            "failed": failed_count
        })
    }
