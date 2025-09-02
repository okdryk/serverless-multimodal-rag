import os
import json
import pytest
import decimal
from unittest import mock
from unittest.mock import MagicMock, patch, call
from botocore.exceptions import ClientError, BotoCoreError
from datetime import datetime, timezone, timedelta
import concurrent.futures
from functools import lru_cache
import copy

from chat.generate_response.main import (
    lambda_handler,
    ChunkProcessor,
    ChatManager,
    BedrockService,
    TaskStatusManager,
    MAX_TOKENS,
    TEMPERATURE,
    MAX_WORKERS,
    JST_TIMEZONE
)

PATCH_PATH = "chat.generate_response.main"


class LambdaContextMock:
    """Lambda context のモック"""
    function_name = "test_function"
    memory_limit_in_mb = 512
    invoked_function_arn = "arn:aws:lambda:region:account-id:function:test_function"
    aws_request_id = "test-request-id"


@pytest.fixture(autouse=True)
def set_env_vars(monkeypatch):
    """環境変数の設定"""
    monkeypatch.setenv("REGION", "ap-northeast-1")
    monkeypatch.setenv("MODEL_ID", "anthropic.claude-3-sonnet-20240229-v1:0")
    monkeypatch.setenv("BUCKET", "test-bucket")
    monkeypatch.setenv("USER_CONTENT_TABLE", "test-user-content-table")
    monkeypatch.setenv("TASK_STATUS_TABLE", "test-task-status-table")


@pytest.fixture
def sample_event():
    """テスト用のイベントデータ"""
    return {
        "userId": "user-123",
        "folderId": "folder-456",
        "chatId": "chat-789",
        "requestId": "request-101112",
        "mode": "generate",
        "top5Chunks": [
            {
                "subfolderPath": "documents/",
                "fileName": "test1.pdf",
                "chunkIndex": 0,
                "score": 0.85
            },
            {
                "subfolderPath": "documents/",
                "fileName": "test1.pdf",
                "chunkIndex": 1,
                "score": 0.80
            },
            {
                "subfolderPath": "reports/",
                "fileName": "test2.pdf",
                "chunkIndex": 0,
                "score": 0.75
            }
        ]
    }


@pytest.fixture
def sample_metadata():
    """テスト用のメタデータ"""
    return [
        {
            "index": 0,
            "s3ObjectKey": "documents/test1.pdf",
            "s3ImageObjectKey": "documents/test1_img.png",
            "userId": "user-123",
            "folderId": "folder-456",
            "subfolderPath": "documents/",
            "fileName": "test1.pdf",
            "text": "Sample text content for chunk 0",
            "type": "text"
        },
        {
            "index": 1,
            "s3ObjectKey": "documents/test1.pdf",
            "s3ImageObjectKey": "",
            "userId": "user-123",
            "folderId": "folder-456",
            "subfolderPath": "documents/",
            "fileName": "test1.pdf",
            "text": "Sample text content for chunk 1",
            "type": "text"
        }
    ]


@pytest.fixture
def sample_chat_messages():
    """テスト用の会話履歴"""
    return [
        {
            "role": "user",
            "content": "What is this document about?",
            "timestamp": "2024-01-01T10:00:00+09:00",
            "mode": "generate"
        },
        {
            "role": "assistant",
            "content": "This document discusses various topics.",
            "chunkDetails": [],
            "timestamp": "2024-01-01T10:00:01+09:00",
            "mode": "generate"
        }
    ]


# ChunkProcessor のテスト
class TestChunkProcessor:
    """ChunkProcessor クラスのテスト"""

    @pytest.fixture
    def chunk_processor(self):
        """ChunkProcessor インスタンス"""
        mock_s3 = MagicMock()
        mock_logger = MagicMock()
        return ChunkProcessor(mock_s3, "test-bucket", mock_logger)

    def test_group_chunks_by_file(self, chunk_processor):
        """ファイルごとのチャンクグループ化テスト"""
        chunks = [
            {"subfolderPath": "docs/", "fileName": "file1.pdf", "chunkIndex": 0},
            {"subfolderPath": "docs/", "fileName": "file1.pdf", "chunkIndex": 1},
            {"subfolderPath": "reports/", "fileName": "file2.pdf", "chunkIndex": 0}
        ]

        result = chunk_processor._group_chunks_by_file(chunks)

        assert len(result) == 2
        assert ("docs/", "file1.pdf") in result
        assert ("reports/", "file2.pdf") in result
        assert len(result[("docs/", "file1.pdf")]) == 2
        assert len(result[("reports/", "file2.pdf")]) == 1

    def test_get_metadata_success(self, chunk_processor, sample_metadata):
        """メタデータ取得成功テスト"""
        mock_response = {
            'Body': MagicMock()
        }
        mock_response['Body'].read.return_value = json.dumps(
            sample_metadata).encode()
        chunk_processor.s3_client.get_object.return_value = mock_response

        result = chunk_processor._get_metadata("test/path/metadata.json")

        assert result == sample_metadata
        chunk_processor.s3_client.get_object.assert_called_once_with(
            Bucket="test-bucket", Key="test/path/metadata.json"
        )

    def test_get_metadata_no_such_key(self, chunk_processor):
        """メタデータファイルが存在しない場合のテスト"""
        error = ClientError(
            error_response={'Error': {'Code': 'NoSuchKey'}},
            operation_name='GetObject'
        )
        chunk_processor.s3_client.get_object.side_effect = error

        with pytest.raises(ClientError):
            chunk_processor._get_metadata("test/path/metadata.json")

        chunk_processor.logger.warning.assert_called_once()

    def test_extract_chunk_details(self, chunk_processor, sample_metadata):
        """チャンク詳細抽出テスト"""
        chunks = [
            {"chunkIndex": 0, "score": 0.85},
            {"chunkIndex": 1, "score": 0.80},
            {"chunkIndex": 999, "score": 0.70}  # 存在しないインデックス
        ]

        result = chunk_processor._extract_chunk_details(
            chunks, sample_metadata, "test1.pdf"
        )

        assert len(result) == 2  # 存在しないインデックスは除外される
        assert result[0]["score"] == decimal.Decimal("0.85")
        assert result[0]["text"] == "Sample text content for chunk 0"
        assert result[1]["score"] == decimal.Decimal("0.80")

    def test_create_chunk_detail(self, chunk_processor, sample_metadata):
        """チャンク詳細オブジェクト作成テスト"""
        chunk = {"chunkIndex": 0, "score": 0.85}
        matching_chunk = sample_metadata[0]

        result = chunk_processor._create_chunk_detail(chunk, matching_chunk)

        assert result["score"] == decimal.Decimal("0.85")
        assert result["s3ObjectKey"] == "documents/test1.pdf"
        assert result["userId"] == "user-123"
        assert result["text"] == "Sample text content for chunk 0"

    @patch('concurrent.futures.ThreadPoolExecutor')
    def test_process_chunks(self, mock_executor, chunk_processor, sample_event):
        """チャンク処理メインメソッドのテスト"""
        # モックの設定
        mock_future = MagicMock()
        mock_future.result.return_value = [
            {"score": decimal.Decimal("0.85"), "text": "Test content"}
        ]

        mock_executor_instance = MagicMock()
        mock_executor_instance.submit.return_value = mock_future
        mock_executor_instance.__enter__.return_value = mock_executor_instance
        mock_executor_instance.__exit__.return_value = None
        mock_executor.return_value = mock_executor_instance

        # as_completed のモック
        with patch('concurrent.futures.as_completed', return_value=[mock_future]):
            result = chunk_processor.process_chunks(
                "user-123", "folder-456", sample_event["top5Chunks"]
            )

        assert len(result) >= 0
        mock_executor.assert_called_once_with(max_workers=MAX_WORKERS)


# ChatManager のテスト
class TestChatManager:
    """ChatManager クラスのテスト"""

    @pytest.fixture
    def chat_manager(self):
        """ChatManager インスタンス"""
        mock_table = MagicMock()
        mock_logger = MagicMock()
        return ChatManager(mock_table, mock_logger)

    def test_get_chat_messages_success(self, chat_manager, sample_chat_messages):
        """会話履歴取得成功テスト"""
        mock_response = {
            'Item': {
                'messages': sample_chat_messages
            }
        }
        chat_manager.user_content_table.get_item.return_value = mock_response

        result = chat_manager.get_chat_messages(
            "user-123", "folder-456", "chat-789")

        assert result == sample_chat_messages
        chat_manager.user_content_table.get_item.assert_called_once_with(
            Key={'PK': 'USER#user-123', 'SK': 'CHAT#folder-456#chat-789'}
        )

    def test_get_chat_messages_not_found(self, chat_manager):
        """会話履歴が存在しない場合のテスト"""
        chat_manager.user_content_table.get_item.return_value = {}

        result = chat_manager.get_chat_messages(
            "user-123", "folder-456", "chat-789")

        assert result == []

    def test_get_chat_messages_client_error(self, chat_manager):
        """DynamoDB エラー時のテスト"""
        error = ClientError(
            error_response={'Error': {'Code': 'ResourceNotFoundException'}},
            operation_name='GetItem'
        )
        chat_manager.user_content_table.get_item.side_effect = error

        result = chat_manager.get_chat_messages(
            "user-123", "folder-456", "chat-789")

        assert result == []
        chat_manager.logger.error.assert_called_once()

    def test_update_chat_messages_success(self, chat_manager):
        """会話履歴更新成功テスト"""
        chunk_details = [{"score": decimal.Decimal("0.85"), "text": "Test"}]
        timestamp = "2024-01-01T10:00:00+09:00"

        chat_manager.update_chat_messages(
            "user-123", "folder-456", "chat-789", "Test response", "generate", chunk_details, timestamp
        )

        chat_manager.user_content_table.update_item.assert_called_once()
        call_args = chat_manager.user_content_table.update_item.call_args
        assert call_args[1]['Key'] == {
            'PK': 'USER#user-123', 'SK': 'CHAT#folder-456#chat-789'}

    def test_update_chat_messages_client_error(self, chat_manager):
        """会話履歴更新エラー時のテスト"""
        error = ClientError(
            error_response={'Error': {'Code': 'ValidationException'}},
            operation_name='UpdateItem'
        )
        chat_manager.user_content_table.update_item.side_effect = error

        with pytest.raises(ClientError):
            chat_manager.update_chat_messages(
                "user-123", "folder-456", "chat-789", "Test response", "generate", [], "timestamp"
            )

        chat_manager.logger.error.assert_called_once()


# BedrockService のテスト
class TestBedrockService:
    """BedrockService クラスのテスト"""

    @pytest.fixture
    def bedrock_service(self):
        """BedrockService インスタンス"""
        mock_client = MagicMock()
        mock_logger = MagicMock()
        return BedrockService(mock_client, "test-model-id", mock_logger)

    def test_create_system_prompt(self, bedrock_service):
        """システムプロンプト作成テスト"""
        chunk_texts = ["Text 1", "Text 2", "Text 3"]

        result = bedrock_service._create_system_prompt(chunk_texts)

        assert "intelligent assistant" in result
        assert "Text 1" in result
        assert "Text 2" in result
        assert "Text 3" in result

    def test_generate_response_success(self, bedrock_service):
        """AIレスポンス生成成功テスト"""
        messages = [{"role": "user", "content": "Test question"}]
        chunk_texts = ["Relevant information"]

        mock_response = {
            "body": MagicMock()
        }
        mock_response_body = {
            "content": [{"text": "Generated response"}]
        }
        mock_response["body"].read.return_value = json.dumps(
            mock_response_body).encode()
        bedrock_service.bedrock_client.invoke_model.return_value = mock_response

        result = bedrock_service.generate_response(messages, chunk_texts)

        assert result == "Generated response"
        bedrock_service.bedrock_client.invoke_model.assert_called_once()
        call_args = bedrock_service.bedrock_client.invoke_model.call_args
        assert call_args[1]['modelId'] == "test-model-id"

    def test_generate_response_skips_invalid_messages(self, bedrock_service):
        """空のcontentを持つ無効なメッセージをスキップすることを確認"""
        messages = [
            {"role": "user", "content": "Valid user message"},
            {"role": "assistant", "content": ""},  # ← 中間の空メッセージ（無効）
            {"role": "user", "content": ""},       # ← 空のuserメッセージ（無効）
            {"role": "user", "content": "Another valid message"}
        ]
        chunk_texts = ["Relevant info"]

        mock_response = {
            "body": MagicMock()
        }
        mock_response_body = {
            "content": [{"text": "Generated response"}]
        }
        mock_response["body"].read.return_value = json.dumps(
            mock_response_body).encode()
        bedrock_service.bedrock_client.invoke_model.return_value = mock_response

        result = bedrock_service.generate_response(messages, chunk_texts)

        assert result == "Generated response"

        # 呼び出し時のメッセージに無効なものが含まれていないことを確認
        call_args = bedrock_service.bedrock_client.invoke_model.call_args
        called_body = json.loads(call_args[1]['body'])
        sent_messages = called_body['messages']
        assert len(sent_messages) == 2
        assert all(m["content"] for m in sent_messages)

        # ログに警告が出ていることを確認
        bedrock_service.logger.warning.assert_called()

    def test_generate_response_allows_empty_final_assistant_message(self, bedrock_service):
        """最後のassistantメッセージが空の場合はスキップされないことを確認"""
        messages = [
            {"role": "user", "content": "Valid message"},
            {"role": "assistant", "content": ""}  # ← 最後の空 assistant（有効）
        ]
        chunk_texts = ["Info"]

        mock_response = {
            "body": MagicMock()
        }
        mock_response_body = {
            "content": [{"text": "Response with empty assistant"}]
        }
        mock_response["body"].read.return_value = json.dumps(
            mock_response_body).encode()
        bedrock_service.bedrock_client.invoke_model.return_value = mock_response

        result = bedrock_service.generate_response(messages, chunk_texts)

        assert result == "Response with empty assistant"

        call_args = bedrock_service.bedrock_client.invoke_model.call_args
        called_body = json.loads(call_args[1]['body'])
        sent_messages = called_body['messages']
        assert len(sent_messages) == 2
        assert sent_messages[-1]["role"] == "assistant"
        assert sent_messages[-1]["content"] == ""

    def test_generate_response_client_error(self, bedrock_service):
        """Bedrock API エラー時のテスト"""
        error = ClientError(
            error_response={'Error': {'Code': 'ThrottlingException'}},
            operation_name='InvokeModel'
        )
        bedrock_service.bedrock_client.invoke_model.side_effect = error

        with pytest.raises(ClientError):
            bedrock_service.generate_response([], [])

        bedrock_service.logger.error.assert_called_once()


# TaskStatusManager のテスト
class TestTaskStatusManager:
    """TaskStatusManager クラスのテスト"""

    @pytest.fixture
    def task_status_manager(self):
        """TaskStatusManager インスタンス"""
        mock_table = MagicMock()
        mock_logger = MagicMock()
        return TaskStatusManager(mock_table, mock_logger)

    def test_update_request_status_success(self, task_status_manager):
        """リクエストステータス更新成功テスト"""
        task_status_manager.update_request_status(
            "user-123", "folder-456", "chat-789", "request-101112",
            "Success response", "SUCCEEDED", "2024-01-01T10:00:00+09:00"
        )

        task_status_manager.task_status_table.update_item.assert_called_once()
        call_args = task_status_manager.task_status_table.update_item.call_args
        expected_pk = "REQUEST#request-101112"
        expected_sk = "USER#user-123#FOLDER#folder-456#CHAT#chat-789"
        assert call_args[1]['Key']['PK'] == expected_pk
        assert call_args[1]['Key']['SK'] == expected_sk

    def test_update_request_status_client_error(self, task_status_manager):
        """リクエストステータス更新エラー時のテスト"""
        error = ClientError(
            error_response={'Error': {'Code': 'ValidationException'}},
            operation_name='UpdateItem'
        )
        task_status_manager.task_status_table.update_item.side_effect = error

        with pytest.raises(ClientError):
            task_status_manager.update_request_status(
                "user-123", "folder-456", "chat-789", "request-101112",
                "Content", "FAILED", "timestamp"
            )

        task_status_manager.logger.error.assert_called_once()


# lambda_handler のテスト
class TestLambdaHandler:
    """lambda_handler 関数のテスト"""

    @patch(f'{PATCH_PATH}.TaskStatusManager')
    @patch(f'{PATCH_PATH}.BedrockService')
    @patch(f'{PATCH_PATH}.ChatManager')
    @patch(f'{PATCH_PATH}.ChunkProcessor')
    @patch(f'{PATCH_PATH}.dynamodb')
    @patch(f'{PATCH_PATH}.s3')
    @patch(f'{PATCH_PATH}.bedrock')
    def test_lambda_handler_success(self, mock_bedrock, mock_s3, mock_dynamodb,
                                    mock_chunk_processor_class, mock_chat_manager_class,
                                    mock_bedrock_service_class, mock_task_status_manager_class,
                                    sample_event):
        """lambda_handler 成功テスト"""
        # モックの設定
        mock_chunk_processor = MagicMock()
        mock_chunk_processor.process_chunks.return_value = [
            {"text": "Sample text", "score": decimal.Decimal("0.85")}
        ]
        mock_chunk_processor_class.return_value = mock_chunk_processor

        mock_chat_manager = MagicMock()
        mock_chat_manager.get_chat_messages.return_value = [
            {"role": "user", "content": "Test question"}
        ]
        mock_chat_manager_class.return_value = mock_chat_manager

        mock_bedrock_service = MagicMock()
        mock_bedrock_service.generate_response.return_value = "Generated response"
        mock_bedrock_service_class.return_value = mock_bedrock_service

        mock_task_status_manager = MagicMock()
        mock_task_status_manager_class.return_value = mock_task_status_manager

        context = LambdaContextMock()

        result = lambda_handler(sample_event, context)

        assert result['statusCode'] == 200
        mock_chunk_processor.process_chunks.assert_called_once()
        mock_chat_manager.get_chat_messages.assert_called_once()
        mock_bedrock_service.generate_response.assert_called_once()
        mock_chat_manager.update_chat_messages.assert_called_once()
        mock_task_status_manager.update_request_status.assert_called_once()

    def test_lambda_handler_missing_required_field(self):
        """必須フィールド不足時のテスト"""
        invalid_event = {
            "userId": "user-123",
            # folderId が不足
            "chatId": "chat-789",
            "requestId": "request-101112",
            "top5Chunks": [],
            "mode": "generate"
        }
        context = LambdaContextMock()

        with pytest.raises(ValueError, match="Missing required field: folderId"):
            lambda_handler(invalid_event, context)

    @patch(f'{PATCH_PATH}.TaskStatusManager')
    @patch(f'{PATCH_PATH}.BedrockService')
    @patch(f'{PATCH_PATH}.ChatManager')
    @patch(f'{PATCH_PATH}.ChunkProcessor')
    @patch(f'{PATCH_PATH}.dynamodb')
    @patch(f'{PATCH_PATH}.s3')
    @patch(f'{PATCH_PATH}.bedrock')
    def test_lambda_handler_no_chunk_texts(self, mock_bedrock, mock_s3, mock_dynamodb,
                                           mock_chunk_processor_class, mock_chat_manager_class,
                                           mock_bedrock_service_class, mock_task_status_manager_class,
                                           sample_event):
        """有効なチャンクテキストがない場合のテスト"""
        # モックの設定
        mock_chunk_processor = MagicMock()
        mock_chunk_processor.process_chunks.return_value = []  # 空のリスト
        mock_chunk_processor_class.return_value = mock_chunk_processor

        mock_chat_manager = MagicMock()
        mock_chat_manager.get_chat_messages.return_value = []
        mock_chat_manager_class.return_value = mock_chat_manager

        mock_bedrock_service = MagicMock()
        mock_bedrock_service_class.return_value = mock_bedrock_service

        mock_task_status_manager = MagicMock()
        mock_task_status_manager_class.return_value = mock_task_status_manager

        context = LambdaContextMock()

        result = lambda_handler(sample_event, context)

        assert result['statusCode'] == 200
        # デフォルトメッセージで更新されることを確認
        mock_chat_manager.update_chat_messages.assert_called_once()
        call_args = mock_chat_manager.update_chat_messages.call_args[0]
        assert "関連する情報を見つけることができませんでした" in call_args[3]

    @patch(f'{PATCH_PATH}.TaskStatusManager')
    @patch(f'{PATCH_PATH}.BedrockService')
    @patch(f'{PATCH_PATH}.ChatManager')
    @patch(f'{PATCH_PATH}.ChunkProcessor')
    @patch(f'{PATCH_PATH}.dynamodb')
    @patch(f'{PATCH_PATH}.s3')
    @patch(f'{PATCH_PATH}.bedrock')
    def test_lambda_handler_exception_handling(self, mock_bedrock, mock_s3, mock_dynamodb,
                                               mock_chunk_processor_class, mock_chat_manager_class,
                                               mock_bedrock_service_class, mock_task_status_manager_class,
                                               sample_event):
        """例外処理のテスト"""
        # チャンク処理で例外を発生させる
        mock_chunk_processor = MagicMock()
        mock_chunk_processor.process_chunks.side_effect = Exception(
            "Test error")
        mock_chunk_processor_class.return_value = mock_chunk_processor

        mock_chat_manager = MagicMock()
        mock_chat_manager_class.return_value = mock_chat_manager

        mock_bedrock_service = MagicMock()
        mock_bedrock_service_class.return_value = mock_bedrock_service

        mock_task_status_manager = MagicMock()
        mock_task_status_manager_class.return_value = mock_task_status_manager

        context = LambdaContextMock()

        with pytest.raises(Exception, match="Test error"):
            lambda_handler(sample_event, context)

        # エラー時のステータス更新が呼ばれることを確認
        mock_task_status_manager.update_request_status.assert_called()


# 定数のテスト
def test_constants():
    """定数の値をテスト"""
    assert MAX_TOKENS == 4096
    assert TEMPERATURE == 0
    assert MAX_WORKERS == 5
    assert JST_TIMEZONE == timezone(timedelta(hours=9))


# 統合テスト
class TestIntegration:
    """統合テスト"""

    @patch(f'{PATCH_PATH}.task_status_table')
    @patch(f'{PATCH_PATH}.user_content_table')
    @patch(f'{PATCH_PATH}.bedrock')
    @patch(f'{PATCH_PATH}.s3')
    @patch(f'{PATCH_PATH}.dynamodb')
    def test_end_to_end_workflow(self, mock_dynamodb, mock_s3, mock_bedrock,
                                 mock_user_table, mock_task_table,
                                 sample_event, sample_metadata, sample_chat_messages):
        """エンドツーエンドのワークフローテスト"""
        # DynamoDB テーブルのモック設定
        mock_user_table.get_item.return_value = {
            'Item': {'messages': sample_chat_messages}
        }

        # S3 のモック設定
        mock_s3_response = {
            'Body': MagicMock()
        }
        mock_s3_response['Body'].read.return_value = json.dumps(
            sample_metadata).encode()
        mock_s3.get_object.return_value = mock_s3_response

        # Bedrock のモック設定
        mock_bedrock_response = {
            "body": MagicMock()
        }
        mock_bedrock_response_body = {
            "content": [{"text": "This is a generated response"}]
        }
        mock_bedrock_response["body"].read.return_value = json.dumps(
            mock_bedrock_response_body).encode()
        mock_bedrock.invoke_model.return_value = mock_bedrock_response

        context = LambdaContextMock()

        result = lambda_handler(sample_event, context)

        # 結果の検証
        assert result['statusCode'] == 200

        # 各サービスが適切に呼ばれたかを確認
        mock_s3.get_object.assert_called()
        mock_bedrock.invoke_model.assert_called()
        mock_user_table.update_item.assert_called()
        mock_task_table.update_item.assert_called()

    @patch(f'{PATCH_PATH}.task_status_table')
    @patch(f'{PATCH_PATH}.user_content_table')
    @patch(f'{PATCH_PATH}.bedrock')
    @patch(f'{PATCH_PATH}.s3')
    @patch(f'{PATCH_PATH}.dynamodb')
    def test_end_to_end_workflow_retrieve(self, mock_dynamodb, mock_s3, mock_bedrock,
                                          mock_user_table, mock_task_table,
                                          sample_event, sample_metadata, sample_chat_messages):
        """エンドツーエンドのワークフローテスト"""
        # DynamoDB テーブルのモック設定
        mock_user_table.get_item.return_value = {
            'Item': {'messages': sample_chat_messages}
        }

        # S3 のモック設定
        mock_s3_response = {
            'Body': MagicMock()
        }
        mock_s3_response['Body'].read.return_value = json.dumps(
            sample_metadata).encode()
        mock_s3.get_object.return_value = mock_s3_response

        # Bedrock のモック設定
        mock_bedrock_response = {
            "body": MagicMock()
        }
        mock_bedrock_response_body = {
            "content": [{"text": "This is a generated response"}]
        }
        mock_bedrock_response["body"].read.return_value = json.dumps(
            mock_bedrock_response_body).encode()
        # mock_bedrock.invoke_model.return_value = mock_bedrock_response

        context = LambdaContextMock()
        sample_retrieve_event = copy.deepcopy(sample_event)
        sample_retrieve_event['mode'] = 'retrieve'

        result = lambda_handler(sample_retrieve_event, context)

        # 結果の検証
        assert result['statusCode'] == 200

        # 各サービスが適切に呼ばれたかを確認
        mock_s3.get_object.assert_called()
        mock_bedrock.invoke_model.assert_not_called()  # Bedrock を呼び出さない
        mock_user_table.update_item.assert_called()
        mock_task_table.update_item.assert_called()


if __name__ == "__main__":
    pytest.main([__file__])
