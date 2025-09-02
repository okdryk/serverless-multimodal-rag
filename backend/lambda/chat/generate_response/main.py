import json
import os
import boto3
import decimal
from datetime import datetime, timezone, timedelta
from aws_lambda_powertools import Logger, Tracer, Metrics
from aws_lambda_powertools.utilities.typing import LambdaContext
from aws_lambda_powertools.metrics import MetricUnit
from collections import defaultdict
from typing import Dict, List, Any, Optional, Tuple
from botocore.exceptions import ClientError
import concurrent.futures
from functools import lru_cache

# 環境変数
REGION = os.environ['REGION']
MODEL_ID = os.environ['MODEL_ID']
BUCKET = os.environ['BUCKET']
USER_CONTENT_TABLE = os.environ['USER_CONTENT_TABLE']
TASK_STATUS_TABLE = os.environ['TASK_STATUS_TABLE']

# AWS リソースの初期化
dynamodb = boto3.resource('dynamodb', region_name=REGION)
user_content_table = dynamodb.Table(USER_CONTENT_TABLE)
task_status_table = dynamodb.Table(TASK_STATUS_TABLE)
s3 = boto3.client('s3')
bedrock = boto3.client('bedrock-runtime', region_name=REGION)

# PowerTools の初期化
logger = Logger()
tracer = Tracer()
metrics = Metrics()

# 定数
MAX_TOKENS = 4096
TEMPERATURE = 0
MAX_WORKERS = 5
JST_TIMEZONE = timezone(timedelta(hours=9))


class ChunkProcessor:
    """チャンク処理を担当するクラス"""

    def __init__(self, s3_client, bucket: str, logger):
        self.s3_client = s3_client
        self.bucket = bucket
        self.logger = logger

    @tracer.capture_method
    def process_chunks(self, user_id: str, folder_id: str, top_5_chunks: List[Dict]) -> List[Dict[str, Any]]:
        """チャンクを並列処理して詳細情報を取得"""
        chunks_by_file = self._group_chunks_by_file(top_5_chunks)
        chunk_details_lists = []

        with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_to_file = {
                executor.submit(self._process_file_chunks, user_id, folder_id, file_key, chunks): file_key
                for file_key, chunks in chunks_by_file.items()
            }

            for future in concurrent.futures.as_completed(future_to_file):
                try:
                    file_chunk_details = future.result()
                    chunk_details_lists.extend(file_chunk_details)
                except Exception as e:
                    file_key = future_to_file[future]
                    self.logger.error(f"Error processing file {file_key}: {e}")
                    continue

        return sorted(chunk_details_lists, key=lambda x: x['score'], reverse=True)

    def _group_chunks_by_file(self, chunks: List[Dict]) -> Dict[Tuple[str, str], List[Dict]]:
        """ファイルごとにチャンクをグループ化"""
        chunks_by_file = defaultdict(list)
        for chunk in chunks:
            key = (chunk['subfolderPath'], chunk['fileName'])
            chunks_by_file[key].append(chunk)
        return chunks_by_file

    def _process_file_chunks(self, user_id: str, folder_id: str,
                             file_key: Tuple[str, str], chunks: List[Dict]) -> List[Dict[str, Any]]:
        """単一ファイルのチャンクを処理"""
        subfolder_path, file_name = file_key
        metadata_path = f"users/{user_id}/{folder_id}/indexes/{subfolder_path}{file_name}.metadata.json"

        try:
            metadata_json = self._get_metadata(metadata_path)
            return self._extract_chunk_details(chunks, metadata_json, file_name)
        except Exception as e:
            self.logger.error(f"Failed to process file {file_name}: {e}")
            return []

    @lru_cache(maxsize=100)
    def _get_metadata(self, metadata_path: str) -> List[Dict]:
        """S3からメタデータを取得（キャッシュ機能付き）"""
        try:
            response = self.s3_client.get_object(
                Bucket=self.bucket, Key=metadata_path)
            return json.loads(response['Body'].read())
        except ClientError as e:
            if e.response['Error']['Code'] == 'NoSuchKey':
                self.logger.warning(
                    f"Metadata file not found: {metadata_path}")
            else:
                self.logger.error(
                    f"Error retrieving metadata from {metadata_path}: {e}")
            raise

    def _extract_chunk_details(self, chunks: List[Dict], metadata_json: List[Dict],
                               file_name: str) -> List[Dict[str, Any]]:
        """メタデータからチャンク詳細を抽出"""
        chunk_details = []

        # インデックスでメタデータを高速検索するための辞書を作成
        metadata_index = {
            item.get("index"): item
            for item in metadata_json
            if item.get("index") is not None
        }

        for chunk in chunks:
            chunk_index = chunk["chunkIndex"]
            matching_chunk = metadata_index.get(chunk_index)

            if not matching_chunk:
                self.logger.warning(
                    f"No matching metadata found for chunkIndex {chunk_index} in file {file_name}")
                continue

            try:
                chunk_details.append(
                    self._create_chunk_detail(chunk, matching_chunk))
            except Exception as e:
                self.logger.error(
                    f"Error processing chunkIndex {chunk_index} in file {file_name}: {e}")
                continue

        return chunk_details

    def _create_chunk_detail(self, chunk: Dict, matching_chunk: Dict) -> Dict[str, Any]:
        """チャンク詳細オブジェクトを作成"""
        # metadata = matching_chunk.get("metadata", {})
        return {
            "score": decimal.Decimal(str(chunk["score"])),
            "s3ObjectKey": matching_chunk.get("s3ObjectKey"),
            "s3ImageObjectKey": matching_chunk.get("s3ImageObjectKey", ""),
            "userId": matching_chunk.get("userId"),
            "folderId": matching_chunk.get("folderId"),
            "subfolderPath": matching_chunk.get("subfolderPath", ""),
            "fileName": matching_chunk.get("fileName"),
            "chunkIndex": matching_chunk.get("index"),
            "text": matching_chunk.get("text"),
            "type": matching_chunk.get("type", "text")

        }


class ChatManager:
    """会話履歴の管理を担当するクラス"""

    def __init__(self, user_content_table, logger):
        self.user_content_table = user_content_table
        self.logger = logger

    @tracer.capture_method
    def get_chat_messages(self, user_id: str, folder_id: str, chat_id: str) -> List[Dict]:
        """会話履歴を取得"""
        try:
            response = self.user_content_table.get_item(
                Key={'PK': f"USER#{user_id}",
                     'SK': f"CHAT#{folder_id}#{chat_id}"},
            )
            return response.get('Item', {}).get('messages', [])
        except ClientError as e:
            self.logger.error(
                f"Error retrieving messages from memory table: {e}")
            metrics.add_metric(name="messagesRetrievalError",
                               unit=MetricUnit.Count, value=1)
            return []

    @tracer.capture_method
    def update_chat_messages(self, userid: str, folder_id: str, chat_id: str, response: str,
                             chunk_details: List[Dict], mode: str, timestamp: str) -> None:
        """会話履歴を更新"""
        try:
            self.user_content_table.update_item(
                Key={'PK': f"USER#{userid}", 'SK': f"CHAT#{folder_id}#{chat_id}"},
                UpdateExpression="SET messages = list_append(if_not_exists(messages, :empty_list), :new_message)",
                ExpressionAttributeValues={
                    ':empty_list': [],
                    ':new_message': [{
                        'content': response,
                        'role': 'assistant',
                        'chunkDetails': chunk_details,
                        'mode': mode,
                        'timestamp': timestamp
                    }]
                },
                ReturnValues="UPDATED_NEW"
            )
        except ClientError as e:
            self.logger.error(f"Error updating chat messages: {e}")
            metrics.add_metric(name="messagesUpdateError",
                               unit=MetricUnit.Count, value=1)
            raise


class BedrockService:
    """Bedrock AI サービスとの通信を担当するクラス"""

    def __init__(self, bedrock_client, model_id: str, logger):
        self.bedrock_client = bedrock_client
        self.model_id = model_id
        self.logger = logger

    @tracer.capture_method
    def generate_response(self, messages: List[Dict], chunk_texts: List[str]) -> str:
        """AIレスポンスを生成"""
        system_prompt = self._create_system_prompt(chunk_texts)

        validated_messages = []
        for i, message in enumerate(messages):
            content = message.get("content", "")
            role = message.get("role", "")
            is_last = i == len(messages) - 1

            if content or (role == "assistant" and is_last):
                validated_messages.append(message)
            else:
                self.logger.warning(
                    f"Skipping invalid message at index {i}: {message}")

        messages = validated_messages

        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": MAX_TOKENS,
            "temperature": TEMPERATURE,
            "system": system_prompt,
            "messages": messages
        })

        try:
            response = self.bedrock_client.invoke_model(
                modelId=self.model_id,
                contentType='application/json',
                accept='application/json',
                body=body
            )

            response_body = json.loads(
                response.get("body").read().decode('utf-8'))
            generated_response = response_body.get("content")[0].get("text")

            metrics.add_metric(name="BedrockInvocation",
                               unit=MetricUnit.Count, value=1)
            return generated_response

        except ClientError as e:
            self.logger.error(f"Error during Bedrock response generation: {e}")
            metrics.add_metric(name="BedrockError",
                               unit=MetricUnit.Count, value=1)
            raise

    def _create_system_prompt(self, chunk_texts: List[str]) -> str:
        """システムプロンプトを作成"""
        return (
            "You are an intelligent assistant that can synthesize information from multiple retrieved documents. "
            "Your task is to use the information provided below to answer the user's question. "
            "If you find conflicting information, clarify the uncertainty. "
            "Your response should be based solely on the information you have access to, and if the answer is unclear, you should state so."
            f"\n\nInformations:\n{chr(10).join(chunk_texts)}"
        )


class TaskStatusManager:
    """リクエストステータスの管理を担当するクラス"""

    def __init__(self, task_status_table, logger):
        self.task_status_table = task_status_table
        self.logger = logger

    @tracer.capture_method
    def update_request_status(self, user_id: str, folder_id: str, chat_id: str, request_id: str, content: str,
                              status: str, timestamp: str) -> None:
        """リクエストステータスを更新"""
        try:
            self.task_status_table.update_item(
                Key={
                    'PK': f"REQUEST#{request_id}",
                    'SK': f"USER#{user_id}#FOLDER#{folder_id}#CHAT#{chat_id}"
                },
                UpdateExpression='SET #answer = :answer, #s = :s, #u = :u',
                ExpressionAttributeNames={
                    '#answer': 'answer',
                    '#s': 'status',
                    '#u': 'updatedAt'
                },
                ExpressionAttributeValues={
                    ':answer': json.dumps(content, ensure_ascii=False),
                    ':s': status,
                    ':u': timestamp
                }
            )
        except ClientError as e:
            self.logger.error(f"Error updating request status: {e}")
            metrics.add_metric(name="RequestStatusUpdateError",
                               unit=MetricUnit.Count, value=1)
            raise


@logger.inject_lambda_context(log_event=True)
@tracer.capture_lambda_handler
@metrics.log_metrics
def lambda_handler(event: Dict[str, Any], context: LambdaContext) -> Dict[str, Any]:
    """メインのLambdaハンドラー"""

    # イベントデータの検証
    required_fields = ['userId', 'folderId',
                       'chatId', 'requestId', 'mode', 'top5Chunks']
    for field in required_fields:
        if field not in event:
            raise ValueError(f"Missing required field: {field}")

    user_id = event['userId']
    folder_id = event['folderId']
    chat_id = event['chatId']
    request_id = event['requestId']
    top_5_chunks = event['top5Chunks']
    mode = event['mode']

    # サービスクラスの初期化
    chunk_processor = ChunkProcessor(s3, BUCKET, logger)
    chat_manager = ChatManager(user_content_table, logger)
    bedrock_service = BedrockService(bedrock, MODEL_ID, logger)
    task_status_manager = TaskStatusManager(task_status_table, logger)

    timestamp = datetime.now(JST_TIMEZONE).isoformat()

    try:
        # 会話履歴を取得
        messages_history = chat_manager.get_chat_messages(
            user_id, folder_id, chat_id)
        messages = [{"role": message['role'], "content": message['content']}
                    for message in messages_history]

        # チャンクを処理
        chunk_details_lists = chunk_processor.process_chunks(
            user_id, folder_id, top_5_chunks)
        chunk_texts = [chunk_detail['text']
                       for chunk_detail in chunk_details_lists if chunk_detail.get('text')]

        if not chunk_texts:
            logger.warning("No valid chunk texts found")
            generated_response = "申し訳ございませんが、関連する情報を見つけることができませんでした。"
        else:
            if mode == 'generate':
                # AIレスポンスを生成
                generated_response = bedrock_service.generate_response(
                    messages, chunk_texts)
            else:
                generated_response = ""

        # 会話履歴を更新
        chat_manager.update_chat_messages(
            user_id, folder_id, chat_id, generated_response, chunk_details_lists, mode, timestamp
        )

        # リクエストステータスを更新
        task_status_manager.update_request_status(
            user_id, folder_id, chat_id, request_id, generated_response, 'SUCCEEDED', timestamp
        )

        metrics.add_metric(name="SuccessfulRequests",
                           unit=MetricUnit.Count, value=1)
        logger.info(f"Successfully processed request {request_id}")

        return {'statusCode': 200}

    except Exception as e:
        logger.error(f"Error processing request {request_id}: {e}")
        metrics.add_metric(name="FailedRequests",
                           unit=MetricUnit.Count, value=1)
        generated_response = "申し訳ございません。内部エラーが発生しました。"
        chunk_details_lists = chunk_details_lists if 'chunk_details_lists' in locals() else []

        # エラー時のリクエストステータス更新
        try:
            # 会話履歴を更新
            chat_manager.update_chat_messages(
                user_id, folder_id, chat_id, generated_response, chunk_details_lists, mode, timestamp
            )

            task_status_manager.update_request_status(
                user_id, folder_id, chat_id, request_id, str(
                    e), 'FAILED', timestamp
            )
        except Exception as update_error:
            logger.error(
                f"Failed to update request status on error: {update_error}")

        raise
