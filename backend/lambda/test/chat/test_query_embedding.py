import os
import json
import pytest
from unittest import mock
from unittest.mock import patch, MagicMock, ANY
from datetime import datetime, timezone, timedelta
from botocore.exceptions import ClientError
import uuid
import numpy as np
from typing import Dict, Any

PATCH_PATH = "chat.query_embedding.main"


class LambdaContextMock:
    """Lambda Context のモック"""
    function_name = "test_chat_function"
    memory_limit_in_mb = 256
    invoked_function_arn = "arn:aws:lambda:ap-northeast-1:123456789012:function:test_chat_function"
    aws_request_id = "test-request-id"


# フィクスチャ

@pytest.fixture
def mock_env_vars():
    """環境変数のモック"""
    env_vars = {
        "MODEL_ID": "amazon.titan-embed-text-v1",
        "REGION": "ap-northeast-1",
        "STATE_MACHINE": "arn:aws:states:ap-northeast-1:123456789012:stateMachine:test-state-machine",
        "TASK_STATUS_TABLE": "test-task-status-table",
        "USER_CONTENT_TABLE": "test-user-content-table"
    }
    with patch.dict(os.environ, env_vars):
        yield env_vars


@pytest.fixture
def sample_event():
    """テスト用のサンプルイベントデータ"""
    return {
        "body": json.dumps({
            "prompt": "これはテストプロンプトです。",
            "mode": "generate"
        }),
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": "user-123"
                }
            }
        },
        "pathParameters": {
            "folderId": "folder-456",
            "chatId": "chat-789"
        }
    }


@pytest.fixture
def sample_chat_request():
    """ChatRequestサンプル"""
    from chat.query_embedding.main import ChatRequest
    return ChatRequest(
        user_id="user-123",
        folder_id="folder-456",
        chat_id="chat-789",
        prompt_text="これはテストプロンプトです。",
        mode="generate"
    )


@pytest.fixture
def mock_bedrock_client():
    """Bedrockクライアントのモック"""
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response['body'].read.return_value = json.dumps({
        "embedding": [0.1, 0.2, 0.3, 0.4, 0.5]
    }).encode('utf-8')
    mock_client.invoke_model.return_value = mock_response
    return mock_client


@pytest.fixture
def mock_stepfunctions_client():
    """Step Functionsクライアントのモック"""
    mock_client = MagicMock()
    mock_client.start_execution.return_value = {
        "executionArn": "arn:aws:states:execution:test"
    }
    return mock_client


@pytest.fixture
def mock_dynamodb_tables():
    """DynamoDBテーブルのモック"""
    mock_task_table = MagicMock()
    mock_user_table = MagicMock()
    mock_task_table.put_item.return_value = {}
    mock_user_table.update_item.return_value = {"Attributes": {}}
    return mock_task_table, mock_user_table


# ChatRequestValidator のテスト

class TestChatRequestValidator:
    """ChatRequestValidator のテストクラス"""

    def test_validate_event_success(self, sample_event):
        """正常なイベントのバリデーションテスト"""
        from chat.query_embedding.main import ChatRequestValidator

        result = ChatRequestValidator.validate_event(sample_event)

        assert result.user_id == "user-123"
        assert result.folder_id == "folder-456"
        assert result.chat_id == "chat-789"
        assert result.prompt_text == "これはテストプロンプトです。"
        assert result.mode == "generate"

    def test_validate_event_missing_body(self):
        """リクエストボディが欠如している場合のテスト"""
        from chat.query_embedding.main import ChatRequestValidator

        event = {"requestContext": {}, "pathParameters": {}}

        with pytest.raises(ValueError, match="Missing request body"):
            ChatRequestValidator.validate_event(event)

    def test_validate_event_invalid_json(self):
        """無効なJSONの場合のテスト"""
        from chat.query_embedding.main import ChatRequestValidator

        event = {"body": "invalid json"}

        with pytest.raises(ValueError, match="Invalid JSON in request body"):
            ChatRequestValidator.validate_event(event)

    def test_validate_event_missing_prompt(self):
        """プロンプトが欠如している場合のテスト"""
        from chat.query_embedding.main import ChatRequestValidator

        event = {
            "body": json.dumps({"mode": "generate"}),
            "requestContext": {"authorizer": {"claims": {"sub": "user-123"}}},
            "pathParameters": {"folderId": "folder-456", "chatId": "chat-789"}
        }

        with pytest.raises(ValueError, match="Missing 'prompt' in request body"):
            ChatRequestValidator.validate_event(event)

    def test_validate_event_empty_prompt(self):
        """空のプロンプトの場合のテスト"""
        from chat.query_embedding.main import ChatRequestValidator

        event = {
            "body": json.dumps({"prompt": ""}),
            "requestContext": {"authorizer": {"claims": {"sub": "user-123"}}},
            "pathParameters": {"folderId": "folder-456", "chatId": "chat-789"}
        }

        with pytest.raises(ValueError, match="Invalid prompt text"):
            ChatRequestValidator.validate_event(event)

    def test_validate_event_empty_mode(self):
        """モードが欠如している場合のテスト"""
        from chat.query_embedding.main import ChatRequestValidator

        event = {
            "body": json.dumps({"prompt": "test"}),
            "requestContext": {"authorizer": {"claims": {"sub": "user-123"}}},
            "pathParameters": {"folderId": "folder-456", "chatId": "chat-789"}
        }

        with pytest.raises(ValueError, match="Invalid mode"):
            ChatRequestValidator.validate_event(event)

    def test_validate_event_empty_mode(self):
        """空のモードの場合のテスト"""
        from chat.query_embedding.main import ChatRequestValidator

        event = {
            "body": json.dumps({"prompt": "test", "mode": ""}),
            "requestContext": {"authorizer": {"claims": {"sub": "user-123"}}},
            "pathParameters": {"folderId": "folder-456", "chatId": "chat-789"}
        }

        with pytest.raises(ValueError, match="Invalid mode"):
            ChatRequestValidator.validate_event(event)

    def test_validate_event_missing_user_id(self):
        """ユーザーIDが欠如している場合のテスト"""
        from chat.query_embedding.main import ChatRequestValidator

        event = {
            "body": json.dumps({"prompt": "test", "mode": "generate"}),
            "pathParameters": {"folderId": "folder-456", "chatId": "chat-789"}
        }

        with pytest.raises(ValueError, match="Missing authorization context"):
            ChatRequestValidator.validate_event(event)

    @pytest.mark.parametrize("missing_param", ["folderId", "chatId"])
    def test_validate_event_missing_path_params(self, missing_param):
        """パスパラメータが欠如している場合のテスト"""
        from chat.query_embedding.main import ChatRequestValidator

        path_params = {"folderId": "folder-456", "chatId": "chat-789"}
        del path_params[missing_param]

        event = {
            "body": json.dumps({"prompt": "test", "mode": "generate"}),
            "requestContext": {"authorizer": {"claims": {"sub": "user-123"}}},
            "pathParameters": path_params
        }

        with pytest.raises(ValueError, match="Missing folderId or chatId"):
            ChatRequestValidator.validate_event(event)


# EmbeddingService のテスト

class TestEmbeddingService:
    """EmbeddingService のテストクラス"""

    def test_embed_text_success(self, mock_bedrock_client):
        """テキスト埋め込みの正常系テスト"""
        from chat.query_embedding.main import EmbeddingService

        service = EmbeddingService(mock_bedrock_client, "test-model")
        result = service.embed_text("テストテキスト")

        expected = [[0.1, 0.2, 0.3, 0.4, 0.5]]
        assert np.allclose(result, expected)

        mock_bedrock_client.invoke_model.assert_called_once_with(
            modelId="test-model",
            contentType="application/json",
            accept="application/json",
            body=json.dumps({"inputText": "テストテキスト"})
        )

    def test_embed_text_bedrock_error(self, mock_bedrock_client):
        """Bedrockエラーの場合のテスト"""
        from chat.query_embedding.main import EmbeddingService

        mock_bedrock_client.invoke_model.side_effect = ClientError(
            error_response={
                'Error': {'Code': 'ValidationException', 'Message': 'Invalid input'}},
            operation_name='InvokeModel'
        )

        service = EmbeddingService(mock_bedrock_client, "test-model")

        with pytest.raises(ClientError):
            service.embed_text("テストテキスト")

    def test_embed_text_no_embedding_returned(self, mock_bedrock_client):
        """埋め込みベクトルが返されない場合のテスト"""
        from chat.query_embedding.main import EmbeddingService

        mock_response = MagicMock()
        mock_response['body'].read.return_value = json.dumps(
            {}).encode('utf-8')
        mock_bedrock_client.invoke_model.return_value = mock_response

        service = EmbeddingService(mock_bedrock_client, "test-model")

        with pytest.raises(ValueError, match="No embedding returned from Bedrock"):
            service.embed_text("テストテキスト")


# DatabaseService のテスト

class TestDatabaseService:
    """DatabaseService のテストクラス"""

    def test_save_task_status_success(self, mock_dynamodb_tables, sample_chat_request):
        """タスクステータス保存の正常系テスト"""
        from chat.query_embedding.main import DatabaseService

        task_table, user_table = mock_dynamodb_tables
        service = DatabaseService(task_table, user_table)

        request_id = "test-request-123"
        timestamp = "2024-01-15T10:30:00+09:00"

        service.save_task_status(sample_chat_request, request_id, timestamp)

        task_table.put_item.assert_called_once_with(
            Item={
                'PK': f'REQUEST#{request_id}',
                'SK': f'USER#{sample_chat_request.user_id}#FOLDER#{sample_chat_request.folder_id}#CHAT#{sample_chat_request.chat_id}',
                'query_text': sample_chat_request.prompt_text,
                'mode': sample_chat_request.mode,
                'status': 'PROCESSING',
                'createdAt': timestamp,
                'updatedAt': timestamp,
                'answer': None,
            }
        )

    def test_save_task_status_dynamodb_error(self, mock_dynamodb_tables, sample_chat_request):
        """DynamoDBエラーの場合のテスト"""
        from chat.query_embedding.main import DatabaseService

        task_table, user_table = mock_dynamodb_tables
        task_table.put_item.side_effect = ClientError(
            error_response={
                'Error': {'Code': 'ValidationException', 'Message': 'Invalid item'}},
            operation_name='PutItem'
        )

        service = DatabaseService(task_table, user_table)

        with pytest.raises(ClientError):
            service.save_task_status(
                sample_chat_request, "test-id", "timestamp")

    def test_append_user_message_success(self, mock_dynamodb_tables, sample_chat_request):
        """ユーザーメッセージ追加の正常系テスト"""
        from chat.query_embedding.main import DatabaseService

        task_table, user_table = mock_dynamodb_tables
        service = DatabaseService(task_table, user_table)

        timestamp = "2024-01-15T10:30:00+09:00"

        service.append_user_message(sample_chat_request, timestamp)

        expected_message = {
            'timestamp': timestamp,
            'role': 'user',
            'content': sample_chat_request.prompt_text,
            'mode': sample_chat_request.mode
        }

        user_table.update_item.assert_called_once_with(
            Key={
                "PK": f"USER#{sample_chat_request.user_id}",
                "SK": f"CHAT#{sample_chat_request.folder_id}#{sample_chat_request.chat_id}"
            },
            UpdateExpression="SET messages = list_append(if_not_exists(messages, :empty_list), :new_message)",
            ExpressionAttributeValues={
                ':new_message': [expected_message],
                ':empty_list': []
            },
            ReturnValues="UPDATED_NEW"
        )

    def test_append_user_message_dynamodb_error(self, mock_dynamodb_tables, sample_chat_request):
        """DynamoDBエラーの場合のテスト"""
        from chat.query_embedding.main import DatabaseService

        task_table, user_table = mock_dynamodb_tables
        user_table.update_item.side_effect = ClientError(
            error_response={
                'Error': {'Code': 'ValidationException', 'Message': 'Invalid update'}},
            operation_name='UpdateItem'
        )

        service = DatabaseService(task_table, user_table)

        with pytest.raises(ClientError):
            service.append_user_message(sample_chat_request, "timestamp")


# WorkflowService のテスト

class TestWorkflowService:
    """WorkflowService のテストクラス"""

    def test_start_workflow_success(self, mock_stepfunctions_client, sample_chat_request):
        """ワークフロー開始の正常系テスト"""
        from chat.query_embedding.main import WorkflowService

        service = WorkflowService(
            mock_stepfunctions_client, "test-state-machine-arn")
        query_vector = [[0.1, 0.2, 0.3]]
        request_id = "test-request-123"

        service.start_workflow(sample_chat_request, query_vector, request_id)

        expected_input = {
            "userId": sample_chat_request.user_id,
            "folderId": sample_chat_request.folder_id,
            "chatId": sample_chat_request.chat_id,
            "queryVector": query_vector,
            "requestId": request_id,
            "mode": sample_chat_request.mode
        }

        mock_stepfunctions_client.start_execution.assert_called_once_with(
            stateMachineArn="test-state-machine-arn",
            name=request_id,
            input=json.dumps(expected_input)
        )

    def test_start_workflow_stepfunctions_error(self, mock_stepfunctions_client, sample_chat_request):
        """Step Functionsエラーの場合のテスト"""
        from chat.query_embedding.main import WorkflowService

        mock_stepfunctions_client.start_execution.side_effect = ClientError(
            error_response={'Error': {
                'Code': 'StateMachineDoesNotExist', 'Message': 'State machine not found'}},
            operation_name='StartExecution'
        )

        service = WorkflowService(
            mock_stepfunctions_client, "test-state-machine-arn")

        with pytest.raises(ClientError):
            service.start_workflow(sample_chat_request, [
                                   [0.1, 0.2]], "request-id")


# ChatProcessor のテスト

class TestChatProcessor:
    """ChatProcessor のテストクラス"""

    @patch(f"{PATCH_PATH}.uuid.uuid4")
    @patch(f"{PATCH_PATH}.datetime")
    def test_process_chat_request_success(
        self, mock_datetime, mock_uuid, sample_chat_request,
        mock_bedrock_client, mock_stepfunctions_client, mock_dynamodb_tables
    ):
        """チャット処理の正常系テスト"""
        from chat.query_embedding.main import (
            ChatProcessor, EmbeddingService, DatabaseService, WorkflowService
        )

        # モック設定
        mock_uuid.return_value = uuid.UUID(
            '12345678-1234-5678-9012-123456789012')
        mock_now = datetime(2024, 1, 15, 10, 30, 0,
                            tzinfo=timezone(timedelta(hours=9)))
        mock_datetime.now.return_value = mock_now

        task_table, user_table = mock_dynamodb_tables

        # サービスの作成
        embedding_service = EmbeddingService(mock_bedrock_client, "test-model")
        database_service = DatabaseService(task_table, user_table)
        workflow_service = WorkflowService(
            mock_stepfunctions_client, "test-state-machine")

        # プロセッサーの作成（依存性注入）
        processor = ChatProcessor()
        processor.embedding_service = embedding_service
        processor.database_service = database_service
        processor.workflow_service = workflow_service

        # テスト実行
        request_id, timestamp = processor.process_chat_request(
            sample_chat_request)

        # 検証
        assert request_id == "12345678-1234-5678-9012-123456789012"
        assert timestamp == mock_now.isoformat()

        # 各サービスが呼ばれたことを確認
        mock_bedrock_client.invoke_model.assert_called_once()
        task_table.put_item.assert_called_once()
        user_table.update_item.assert_called_once()
        mock_stepfunctions_client.start_execution.assert_called_once()


# Lambda Handler のテスト

class TestLambdaHandler:
    """Lambda Handler のテストクラス"""

    @patch(f"{PATCH_PATH}.stepfunctions")
    @patch(f"{PATCH_PATH}.task_status_table")
    @patch(f"{PATCH_PATH}.user_content_table")
    @patch(f"{PATCH_PATH}.bedrock")
    @patch(f"{PATCH_PATH}.uuid.uuid4")
    @patch(f"{PATCH_PATH}.datetime")
    def test_lambda_handler_success(
        self, mock_datetime, mock_uuid, mock_bedrock, mock_user_table,
        mock_task_table, mock_stepfunctions, sample_event, mock_env_vars
    ):
        """Lambda handler の正常系テスト"""
        # モック設定
        mock_uuid.return_value = uuid.UUID(
            '12345678-1234-5678-9012-123456789012')
        mock_now = datetime(2024, 1, 15, 10, 30, 0,
                            tzinfo=timezone(timedelta(hours=9)))
        mock_datetime.now.return_value = mock_now

        mock_response = MagicMock()
        mock_response['body'].read.return_value = json.dumps({
            "embedding": [0.1, 0.2, 0.3, 0.4, 0.5]
        }).encode('utf-8')
        mock_bedrock.invoke_model.return_value = mock_response

        mock_task_table.put_item.return_value = {}
        mock_user_table.update_item.return_value = {"Attributes": {}}
        mock_stepfunctions.start_execution.return_value = {
            "executionArn": "arn:aws:states:execution"}

        # テスト実行
        from chat.query_embedding.main import lambda_handler
        response = lambda_handler(sample_event, LambdaContextMock())

        # 検証
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["requestId"] == "12345678-1234-5678-9012-123456789012"

        # CORSヘッダーの確認
        assert response["headers"]["Access-Control-Allow-Origin"] == "*"
        assert response["headers"]["Content-Type"] == "application/json"

    def test_lambda_handler_validation_error(self, mock_env_vars):
        """バリデーションエラーの場合のテスト"""
        invalid_event = {"body": "invalid json"}

        from chat.query_embedding.main import lambda_handler
        response = lambda_handler(invalid_event, LambdaContextMock())

        assert response["statusCode"] == 400
        body = json.loads(response["body"])
        assert "error" in body

    @patch(f"{PATCH_PATH}.bedrock")
    def test_lambda_handler_service_error(self, mock_bedrock, sample_event, mock_env_vars):
        """AWS サービスエラーの場合のテスト"""
        mock_bedrock.invoke_model.side_effect = ClientError(
            error_response={
                'Error': {'Code': 'ValidationException', 'Message': 'Invalid input'}},
            operation_name='InvokeModel'
        )

        from chat.query_embedding.main import lambda_handler
        response = lambda_handler(sample_event, LambdaContextMock())

        assert response["statusCode"] == 500
        body = json.loads(response["body"])
        assert "Service error" in body["error"]

    @patch(f"{PATCH_PATH}.ChatRequestValidator.validate_event")
    def test_lambda_handler_unexpected_error(self, mock_validator, sample_event, mock_env_vars):
        """予期しないエラーの場合のテスト"""
        mock_validator.side_effect = Exception("Unexpected error")

        from chat.query_embedding.main import lambda_handler
        response = lambda_handler(sample_event, LambdaContextMock())

        assert response["statusCode"] == 500
        body = json.loads(response["body"])
        assert body["error"] == "Internal server error"


# ヘルパー関数のテスト

class TestHelperFunctions:
    """ヘルパー関数のテストクラス"""

    def test_create_success_response(self):
        """成功レスポンス作成のテスト"""
        from chat.query_embedding.main import create_success_response

        response = create_success_response("test-request-id")

        assert response["statusCode"] == 200
        assert response["headers"]["Content-Type"] == "application/json"
        body = json.loads(response["body"])
        assert body["requestId"] == "test-request-id"

    def test_create_error_response_default(self):
        """エラーレスポンス作成のテスト（デフォルト）"""
        from chat.query_embedding.main import create_error_response

        response = create_error_response("Test error")

        assert response["statusCode"] == 500
        assert response["headers"]["Content-Type"] == "application/json"
        body = json.loads(response["body"])
        assert body["error"] == "Test error"

    def test_create_error_response_custom_status(self):
        """エラーレスポンス作成のテスト（カスタムステータス）"""
        from chat.query_embedding.main import create_error_response

        response = create_error_response("Validation error", 400)

        assert response["statusCode"] == 400
        body = json.loads(response["body"])
        assert body["error"] == "Validation error"


# パラメータ化テスト

@pytest.mark.parametrize("embedding_values,expected_result", [
    ([0.1, 0.2, 0.3], [[0.1, 0.2, 0.3]]),
    ([1.0, -1.0, 0.0], [[1.0, -1.0, 0.0]]),
    (list(range(10)), [list(range(10))]),  # 大きな埋め込みベクトル
])
def test_embedding_service_various_values(embedding_values, expected_result):
    """様々な埋め込みベクトル値でのテスト"""
    from chat.query_embedding.main import EmbeddingService

    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response['body'].read.return_value = json.dumps({
        "embedding": embedding_values
    }).encode('utf-8')
    mock_client.invoke_model.return_value = mock_response

    service = EmbeddingService(mock_client, "test-model")
    result = service.embed_text("test")

    assert np.allclose(result, expected_result)


# 統合テスト

class TestIntegration:
    """統合テストクラス"""

    @patch(f"{PATCH_PATH}.stepfunctions")
    @patch(f"{PATCH_PATH}.task_status_table")
    @patch(f"{PATCH_PATH}.user_content_table")
    @patch(f"{PATCH_PATH}.bedrock")
    @patch(f"{PATCH_PATH}.uuid.uuid4")
    @patch(f"{PATCH_PATH}.datetime")
    def test_full_integration_multiple_requests(
        self, mock_datetime, mock_uuid, mock_bedrock, mock_user_table,
        mock_task_table, mock_stepfunctions, mock_env_vars
    ):
        """複数リクエストでの統合テスト"""
        test_cases = [
            {
                "prompt": "短いテキスト",
                "mode": "generate",
                "user_id": "user-1",
                "folder_id": "folder-1",
                "chat_id": "chat-1"
            },
            {
                "prompt": "これは非常に長いテキストです。" * 10,
                "mode": "generate",
                "user_id": "user-2",
                "folder_id": "folder-2",
                "chat_id": "chat-2"
            }
        ]

        from chat.query_embedding.main import lambda_handler

        for i, test_case in enumerate(test_cases):
            # モック設定
            mock_uuid.return_value = uuid.UUID(
                f'12345678-1234-5678-9012-12345678901{i}')
            mock_now = datetime(2024, 1, 15, 10, 30, i,
                                tzinfo=timezone(timedelta(hours=9)))
            mock_datetime.now.return_value = mock_now

            mock_response = MagicMock()
            mock_response['body'].read.return_value = json.dumps({
                "embedding": [0.1 * (i + 1), 0.2 * (i + 1), 0.3 * (i + 1)]
            }).encode('utf-8')
            mock_bedrock.invoke_model.return_value = mock_response

            mock_task_table.put_item.return_value = {}
            mock_user_table.update_item.return_value = {"Attributes": {}}
            mock_stepfunctions.start_execution.return_value = {
                "executionArn": f"arn:aws:states:execution:{i}"}

            # イベント作成
            event = {
                "body": json.dumps({"prompt": test_case["prompt"], "mode": test_case["mode"]}),
                "requestContext": {
                    "authorizer": {
                        "claims": {"sub": test_case["user_id"]}
                    }
                },
                "pathParameters": {
                    "folderId": test_case["folder_id"],
                    "chatId": test_case["chat_id"]
                }
            }

            # テスト実行
            response = lambda_handler(event, LambdaContextMock())

            # 検証
            assert response["statusCode"] == 200
            body = json.loads(response["body"])
            assert body["requestId"] == f'12345678-1234-5678-9012-12345678901{i}'


# テストヘルパー関数

def create_test_event(prompt="test prompt", user_id="user-123", folder_id="folder-456", chat_id="chat-789"):
    """テスト用イベントを作成するヘルパー関数"""
    return {
        "body": json.dumps({"prompt": prompt, "mode": "generate"}),
        "requestContext": {
            "authorizer": {
                "claims": {"sub": user_id}
            }
        },
        "pathParameters": {
            "folderId": folder_id,
            "chatId": chat_id
        }
    }


# Pytest設定

def pytest_configure(config):
    """pytest設定"""
    config.addinivalue_line(
        "markers", "integration: marks tests as integration tests"
    )
    config.addinivalue_line(
        "markers", "unit: marks tests as unit tests"
    )
