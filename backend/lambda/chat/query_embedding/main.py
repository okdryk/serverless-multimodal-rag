import json
import boto3
import numpy as np
import os
import uuid
from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass
from aws_lambda_powertools import Logger
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

# 環境変数
MODEL_ID = os.environ["MODEL_ID"]
REGION = os.environ["REGION"]
STATE_MACHINE = os.environ["STATE_MACHINE"]
TASK_STATUS_TABLE = os.environ["TASK_STATUS_TABLE"]
USER_CONTENT_TABLE = os.environ["USER_CONTENT_TABLE"]

# AWS クライアント初期化
bedrock = boto3.client('bedrock-runtime', region_name=REGION)
stepfunctions = boto3.client('stepfunctions', region_name=REGION)
dynamodb = boto3.resource('dynamodb', region_name=REGION)
task_status_table = dynamodb.Table(TASK_STATUS_TABLE)
user_content_table = dynamodb.Table(USER_CONTENT_TABLE)

logger = Logger()

# 定数
JST_TIMEZONE = timezone(timedelta(hours=9))
HTTP_STATUS_OK = 200
HTTP_STATUS_BAD_REQUEST = 400
HTTP_STATUS_INTERNAL_ERROR = 500

# CORSヘッダー
CORS_HEADERS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Headers": "*",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "*",
}


@dataclass
class ChatRequest:
    """チャットリクエストのデータクラス"""
    user_id: str
    folder_id: str
    chat_id: str
    prompt_text: str
    mode: str


@dataclass
class EmbeddingResult:
    """埋め込みベクトルの結果"""
    vector: List[float]
    request_id: str
    timestamp: str


class ChatRequestValidator:
    """チャットリクエストのバリデーター"""

    @staticmethod
    def validate_event(event: Dict[str, Any]) -> ChatRequest:
        """イベントデータをバリデートしてChatRequestを作成"""
        try:
            # リクエストボディの解析
            if 'body' not in event:
                raise ValueError("Missing request body")

            event_body = json.loads(event["body"])

            # 必須フィールドの検証
            if 'prompt' not in event_body:
                raise ValueError("Missing 'prompt' in request body")

            prompt_text = event_body['prompt']
            if not prompt_text or not isinstance(prompt_text, str):
                raise ValueError("Invalid prompt text")

            if 'mode' not in event_body:
                raise ValueError("Missing 'mode' in request body")

            mode = event_body['mode']
            if not mode or not isinstance(mode, str):
                raise ValueError("Invalid mode")

            # 認証情報の取得
            if 'requestContext' not in event or 'authorizer' not in event['requestContext']:
                raise ValueError("Missing authorization context")

            user_id = event["requestContext"]["authorizer"]["claims"]["sub"]
            if not user_id:
                raise ValueError("Missing user ID")

            # パスパラメータの取得
            if 'pathParameters' not in event:
                raise ValueError("Missing path parameters")

            path_params = event["pathParameters"]
            folder_id = path_params.get("folderId")
            chat_id = path_params.get("chatId")

            if not folder_id or not chat_id:
                raise ValueError(
                    "Missing folderId or chatId in path parameters")

            return ChatRequest(
                user_id=user_id,
                folder_id=folder_id,
                chat_id=chat_id,
                prompt_text=prompt_text,
                mode=mode
            )

        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON in request body: {str(e)}")
        except KeyError as e:
            raise ValueError(f"Missing required field: {str(e)}")


class EmbeddingService:
    """テキスト埋め込みサービス"""

    def __init__(self, bedrock_client, model_id: str):
        self.bedrock_client = bedrock_client
        self.model_id = model_id

    def embed_text(self, text: str) -> List[float]:
        """テキストを埋め込みベクトルに変換"""
        try:
            body = {"inputText": text}

            response = self.bedrock_client.invoke_model(
                modelId=self.model_id,
                contentType="application/json",
                accept="application/json",
                body=json.dumps(body)
            )

            response_body = json.loads(response['body'].read())
            embedding = response_body.get('embedding')

            if not embedding:
                raise ValueError("No embedding returned from Bedrock")

            return np.array([embedding], dtype='float32').tolist()

        except ClientError as e:
            logger.error(f"Bedrock API error: {e}")
            raise
        except Exception as e:
            logger.error(f"Embedding error: {e}")
            raise


class DatabaseService:
    """データベース操作サービス"""

    def __init__(self, task_table, user_table):
        self.task_table = task_table
        self.user_table = user_table

    def save_task_status(self, request: ChatRequest, request_id: str, timestamp: str) -> None:
        """タスクステータスを保存"""
        try:
            self.task_table.put_item(
                Item={
                    'PK': f'REQUEST#{request_id}',
                    'SK': f'USER#{request.user_id}#FOLDER#{request.folder_id}#CHAT#{request.chat_id}',
                    'query_text': request.prompt_text,
                    'mode': request.mode,
                    'status': 'PROCESSING',
                    'createdAt': timestamp,
                    'updatedAt': timestamp,
                    'answer': None,
                }
            )
            logger.info(f"Task status saved for request: {request_id}")

        except ClientError as e:
            logger.error(f"DynamoDB put_item error: {e}")
            raise

    def append_user_message(self, request: ChatRequest, timestamp: str) -> None:
        """ユーザーメッセージをチャット履歴に追加"""
        try:
            pk = f"USER#{request.user_id}"
            sk = f"CHAT#{request.folder_id}#{request.chat_id}"

            message = {
                'timestamp': timestamp,
                'role': 'user',
                'content': request.prompt_text,
                'mode': request.mode
            }

            self.user_table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET messages = list_append(if_not_exists(messages, :empty_list), :new_message)",
                ExpressionAttributeValues={
                    ':new_message': [message],
                    ':empty_list': []
                },
                ReturnValues="UPDATED_NEW"
            )

            logger.info(f"User message appended for chat: {request.chat_id}")

        except ClientError as e:
            logger.error(f"DynamoDB update_item error: {e}")
            raise


class WorkflowService:
    """ワークフロー実行サービス"""

    def __init__(self, stepfunctions_client, state_machine_arn: str):
        self.stepfunctions_client = stepfunctions_client
        self.state_machine_arn = state_machine_arn

    def start_workflow(self, request: ChatRequest, query_vector: List[float], request_id: str) -> None:
        """Step Functionsワークフローを開始"""
        try:
            input_data = {
                "userId": request.user_id,
                "folderId": request.folder_id,
                "chatId": request.chat_id,
                "queryVector": query_vector,
                "requestId": request_id,
                "mode": request.mode
            }

            self.stepfunctions_client.start_execution(
                stateMachineArn=self.state_machine_arn,
                name=request_id,
                input=json.dumps(input_data)
            )

            logger.info(f"Workflow started for request: {request_id}")

        except ClientError as e:
            logger.error(f"Step Functions start_execution error: {e}")
            raise


class ChatProcessor:
    """チャット処理のメインクラス"""

    def __init__(self):
        self.embedding_service = EmbeddingService(bedrock, MODEL_ID)
        self.database_service = DatabaseService(
            task_status_table, user_content_table)
        self.workflow_service = WorkflowService(stepfunctions, STATE_MACHINE)

    def process_chat_request(self, request: ChatRequest) -> Tuple[str, str]:
        """チャットリクエストを処理"""
        # リクエストIDとタイムスタンプ生成
        request_id = str(uuid.uuid4())
        timestamp = datetime.now(JST_TIMEZONE).isoformat()

        logger.info(f"Processing chat request: {request_id}")

        # テキストの埋め込みベクトル化
        query_vector = self.embedding_service.embed_text(request.prompt_text)

        # データベース操作
        self.database_service.save_task_status(request, request_id, timestamp)
        self.database_service.append_user_message(request, timestamp)

        # ワークフロー開始
        self.workflow_service.start_workflow(request, query_vector, request_id)

        return request_id, timestamp


def create_success_response(request_id: str) -> Dict[str, Any]:
    """成功レスポンスを作成"""
    return {
        "statusCode": HTTP_STATUS_OK,
        "headers": CORS_HEADERS,
        "body": json.dumps({"requestId": request_id})
    }


def create_error_response(error_message: str, status_code: int = HTTP_STATUS_INTERNAL_ERROR) -> Dict[str, Any]:
    """エラーレスポンスを作成"""
    return {
        "statusCode": status_code,
        "headers": CORS_HEADERS,
        "body": json.dumps({"error": error_message})
    }


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """
    Lambda関数のメインハンドラー

    Args:
        event: APIGatewayからのイベントデータ
        context: Lambda実行コンテキスト

    Returns:
        HTTP レスポンス
    """
    try:
        # リクエストの検証とパース
        chat_request = ChatRequestValidator.validate_event(event)

        # チャット処理の実行
        processor = ChatProcessor()
        request_id, _ = processor.process_chat_request(chat_request)

        logger.info(f"Chat request processed successfully: {request_id}")
        return create_success_response(request_id)

    except ValueError as e:
        # バリデーションエラー
        logger.warning(f"Validation error: {str(e)}")
        return create_error_response(str(e), HTTP_STATUS_BAD_REQUEST)

    except ClientError as e:
        # AWS サービスエラー
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        error_message = e.response.get('Error', {}).get('Message', str(e))
        logger.error(f"AWS service error [{error_code}]: {error_message}")
        return create_error_response(f"Service error: {error_message}")

    except Exception as e:
        # その他の予期しないエラー
        logger.exception(f"Unexpected error: {str(e)}")
        return create_error_response("Internal server error")


# テスト用のファクトリー関数（依存性注入をサポート）
def create_chat_processor(
    embedding_service: Optional[EmbeddingService] = None,
    database_service: Optional[DatabaseService] = None,
    workflow_service: Optional[WorkflowService] = None
) -> ChatProcessor:
    """テスト用のChatProcessorファクトリー"""
    processor = ChatProcessor()

    if embedding_service:
        processor.embedding_service = embedding_service
    if database_service:
        processor.database_service = database_service
    if workflow_service:
        processor.workflow_service = workflow_service

    return processor
