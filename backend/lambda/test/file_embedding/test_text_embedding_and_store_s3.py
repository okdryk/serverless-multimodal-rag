import os
import json
import pytest
from unittest import mock
from unittest.mock import patch, MagicMock
from datetime import datetime, timezone, timedelta
from botocore.exceptions import ClientError, BotoCoreError
import sys
from file_embedding.text_embedding_and_store_s3.main import lambda_handler, process_single_task, embed_text, validate_task_data

PATCH_PATH = "file_embedding.text_embedding_and_store_s3.main"


class LambdaContextMock:
    """Lambda Context のモック"""
    function_name = "test_embedding_function"
    memory_limit_in_mb = 256
    invoked_function_arn = "arn:aws:lambda:ap-northeast-1:123456789012:function:test_embedding_function"
    aws_request_id = "test-request-id"


@pytest.fixture
def sample_task():
    """テスト用のサンプルタスクデータ"""
    return {
        "text": "これはテストテキストです。",
        "groupId": "group-123",
        "taskId": "task-456",
        "userId": "user-789",
        "folderId": "folder-abc",
        "fileName": "test.txt",
        "index": 1,
        "type": "text",
        "folderName": "テストフォルダ",
        "subfolderPath": "subfolder",
        "s3ObjectKey": "original/test.txt",
        "s3ImageObjectKey": ""
    }


@pytest.fixture
def sample_sqs_record(sample_task):
    """SQSレコードのサンプル"""
    return {
        "Records": [
            {
                "body": json.dumps(sample_task)
            }
        ]
    }


# 正常系テスト

@mock.patch(f"{PATCH_PATH}.bedrock_runtime")
@mock.patch(f"{PATCH_PATH}.s3_client")
@mock.patch(f"{PATCH_PATH}.ddb")
def test_lambda_handler_success(mock_ddb, mock_s3, mock_bedrock, sample_sqs_record):
    """Lambda handler の正常系テスト"""
    # Bedrock のモック設定
    mock_response = MagicMock()
    mock_response['body'].read.return_value = json.dumps({
        "embedding": [0.1, 0.2, 0.3, 0.4, 0.5]
    }).encode('utf-8')
    mock_bedrock.invoke_model.return_value = mock_response

    # S3 のモック設定
    mock_s3.put_object.return_value = {}

    # DynamoDB のモック設定
    mock_ddb.put_item.return_value = {}

    # テスト実行
    from file_embedding.text_embedding_and_store_s3.main import lambda_handler  # 実際のインポートパスに変更
    response = lambda_handler(sample_sqs_record, LambdaContextMock())

    # 検証
    assert response["statusCode"] == 200
    body = json.loads(response["body"])
    assert body["processed"] == 1
    assert body["failed"] == 0

    # 各サービスが呼ばれたことを確認
    mock_bedrock.invoke_model.assert_called_once()
    mock_s3.put_object.assert_called_once()
    mock_ddb.put_item.assert_called()


@mock.patch(f"{PATCH_PATH}.bedrock_runtime")
def test_embed_text_success(mock_bedrock):
    """テキスト埋め込み処理の正常系テスト"""
    from file_embedding.text_embedding_and_store_s3.main import embed_text

    # モック設定
    mock_response = MagicMock()
    mock_response['body'].read.return_value = json.dumps({
        "embedding": [0.1, 0.2, 0.3]
    }).encode('utf-8')
    mock_bedrock.invoke_model.return_value = mock_response

    # テスト実行
    result = embed_text("テストテキスト")

    # 検証
    assert result == [0.1, 0.2, 0.3]
    mock_bedrock.invoke_model.assert_called_once()


def test_validate_task_data_success(sample_task):
    """タスクデータ検証の正常系テスト"""
    from file_embedding.text_embedding_and_store_s3.main import validate_task_data

    # 正常なデータでは例外が発生しないことを確認
    validate_task_data(sample_task)


@mock.patch(f"{PATCH_PATH}.s3_client")
def test_save_to_s3_success(mock_s3):
    """S3保存の正常系テスト"""
    from file_embedding.text_embedding_and_store_s3.main import save_to_s3

    mock_s3.put_object.return_value = {}

    test_data = {"test": "data", "embedding": [0.1, 0.2]}
    save_to_s3("test-bucket", "test/key.json", test_data)

    mock_s3.put_object.assert_called_once()
    call_args = mock_s3.put_object.call_args
    assert call_args[1]["Bucket"] == "test-bucket"
    assert call_args[1]["Key"] == "test/key.json"
    assert call_args[1]["ContentType"] == "application/json"
    assert call_args[1]["ServerSideEncryption"] == "AES256"


def test_generate_s3_key(sample_task):
    """S3キー生成のテスト"""
    from file_embedding.text_embedding_and_store_s3.main import generate_s3_key

    expected_key = (
        "users/user-789/folder-abc/embeddings/"
        "subfolder/test.txt/chunk1.json"
    )

    result = generate_s3_key(sample_task)
    assert result == expected_key


def test_generate_s3_key_no_subfolder():
    """サブフォルダがない場合のS3キー生成テスト"""
    from file_embedding.text_embedding_and_store_s3.main import generate_s3_key

    task = {
        "userId": "user-123",
        "folderId": "folder-456",
        "fileName": "test.txt",
        "index": 2
    }

    expected_key = (
        "users/user-123/folder-456/embeddings/"
        "test.txt/chunk2.json"
    )

    result = generate_s3_key(task)
    assert result == expected_key


# 異常系テスト

def test_validate_task_data_missing_fields():
    """必須フィールド不足時のテスト"""
    from file_embedding.text_embedding_and_store_s3.main import validate_task_data

    incomplete_task = {
        "text": "test",
        "groupId": "group-123"
        # 他の必須フィールドが不足
    }

    with pytest.raises(ValueError) as exc_info:
        validate_task_data(incomplete_task)

    assert "Missing required fields" in str(exc_info.value)


def test_embed_text_empty_text():
    """空文字での埋め込み処理テスト"""
    from file_embedding.text_embedding_and_store_s3.main import embed_text, EmbeddingError

    with pytest.raises(EmbeddingError) as exc_info:
        embed_text("")

    assert "Text cannot be empty" in str(exc_info.value)


@mock.patch(f"{PATCH_PATH}.bedrock_runtime")
def test_embed_text_bedrock_error(mock_bedrock):
    """Bedrockエラー時のリトライテスト"""
    from file_embedding.text_embedding_and_store_s3.main import embed_text, EmbeddingError

    # ClientError を発生させる
    mock_bedrock.invoke_model.side_effect = ClientError(
        error_response={
            'Error': {'Code': 'ServiceException', 'Message': 'Service error'}},
        operation_name='InvokeModel'
    )

    with pytest.raises(EmbeddingError) as exc_info:
        embed_text("テストテキスト")

    assert "Failed to embed text after" in str(exc_info.value)
    # MAX_RETRIES回呼ばれることを確認
    assert mock_bedrock.invoke_model.call_count == 3  # MAX_RETRIES = 3


@mock.patch(f"{PATCH_PATH}.bedrock_runtime")
def test_embed_text_no_embedding_in_response(mock_bedrock):
    """Bedrockレスポンスに埋め込みが含まれない場合のテスト"""
    from file_embedding.text_embedding_and_store_s3.main import embed_text, EmbeddingError

    mock_response = MagicMock()
    mock_response['body'].read.return_value = json.dumps({
        "someOtherField": "value"
    }).encode('utf-8')
    mock_bedrock.invoke_model.return_value = mock_response

    with pytest.raises(EmbeddingError) as exc_info:
        embed_text("テストテキスト")

    assert "No embedding found in response" in str(exc_info.value)


@mock.patch(f"{PATCH_PATH}.s3_client")
def test_save_to_s3_client_error(mock_s3):
    """S3保存時のClientErrorテスト"""
    from file_embedding.text_embedding_and_store_s3.main import save_to_s3, StorageError

    mock_s3.put_object.side_effect = ClientError(
        error_response={
            'Error': {'Code': 'AccessDenied', 'Message': 'Access denied'}},
        operation_name='PutObject'
    )

    with pytest.raises(StorageError) as exc_info:
        save_to_s3("test-bucket", "test/key.json", {"test": "data"})

    assert "Failed to save to S3 after" in str(exc_info.value)
    assert mock_s3.put_object.call_count == 3  # MAX_RETRIES = 3


@mock.patch(f"{PATCH_PATH}.ddb")
def test_update_task_status_error(mock_ddb):
    """DynamoDB更新エラーのテスト"""
    from file_embedding.text_embedding_and_store_s3.main import update_task_status

    mock_ddb.put_item.side_effect = ClientError(
        error_response={
            'Error': {'Code': 'ResourceNotFoundException', 'Message': 'Table not found'}},
        operation_name='PutItem'
    )

    # エラーが発生してもログ出力のみで例外は発生しない
    update_task_status("group-123", "task-456", "FAILED", "Test error")

    assert mock_ddb.put_item.call_count == 3  # MAX_RETRIES = 3


@mock.patch(f"{PATCH_PATH}.bedrock_runtime")
@mock.patch(f"{PATCH_PATH}.s3_client")
@mock.patch(f"{PATCH_PATH}.ddb")
def test_process_single_task_embedding_error(mock_ddb, mock_s3, mock_bedrock, sample_task):
    """単一タスク処理での埋め込みエラーテスト"""
    from file_embedding.text_embedding_and_store_s3.main import process_single_task, EmbeddingError

    # Bedrockでエラーを発生させる
    mock_bedrock.invoke_model.side_effect = ClientError(
        error_response={
            'Error': {'Code': 'ServiceException', 'Message': 'Service error'}},
        operation_name='InvokeModel'
    )
    mock_ddb.put_item.return_value = {}

    with pytest.raises(EmbeddingError):
        process_single_task(sample_task)

    # FAILEDステータスが記録されることを確認
    mock_ddb.put_item.assert_called()
    call_args = mock_ddb.put_item.call_args[1]
    assert call_args['Item']['status']['S'] == 'FAILED'


def test_lambda_handler_no_records():
    """レコードがない場合のテスト"""
    from file_embedding.text_embedding_and_store_s3.main import lambda_handler

    event = {"Records": []}
    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 200
    body = json.loads(response["body"])
    assert "No records to process" in body


def test_lambda_handler_invalid_json():
    """不正なJSONが含まれる場合のテスト"""
    from file_embedding.text_embedding_and_store_s3.main import lambda_handler

    event = {
        "Records": [
            {"body": "invalid json"}
        ]
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 200
    body = json.loads(response["body"])
    assert body["processed"] == 0
    assert body["failed"] == 1


@mock.patch(f"{PATCH_PATH}.bedrock_runtime")
@mock.patch(f"{PATCH_PATH}.s3_client")
@mock.patch(f"{PATCH_PATH}.ddb")
def test_lambda_handler_mixed_results(mock_ddb, mock_s3, mock_bedrock):
    """成功と失敗が混在する場合のテスト"""
    from file_embedding.text_embedding_and_store_s3.main import lambda_handler

    # 1つ目は成功
    mock_response = MagicMock()
    mock_response['body'].read.return_value = json.dumps({
        "embedding": [0.1, 0.2, 0.3]
    }).encode('utf-8')
    mock_bedrock.invoke_model.return_value = mock_response
    mock_s3.put_object.return_value = {}
    mock_ddb.put_item.return_value = {}

    valid_task = {
        "text": "有効なテキスト",
        "groupId": "group-123",
        "taskId": "task-456",
        "userId": "user-789",
        "folderId": "folder-abc",
        "fileName": "test.txt",
        "index": 1,
        "type": "text"
    }

    event = {
        "Records": [
            {"body": json.dumps(valid_task)},
            {"body": "invalid json"},  # これは失敗する
        ]
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 200
    body = json.loads(response["body"])
    assert body["processed"] == 1
    assert body["failed"] == 1


# パフォーマンステスト

@mock.patch(f"{PATCH_PATH}.bedrock_runtime")
def test_embed_text_retry_success_on_second_attempt(mock_bedrock):
    """2回目の試行で成功するケースのテスト"""
    from file_embedding.text_embedding_and_store_s3.main import embed_text

    # 1回目は失敗、2回目は成功
    mock_response = MagicMock()
    mock_response['body'].read.return_value = json.dumps({
        "embedding": [0.1, 0.2, 0.3]
    }).encode('utf-8')

    mock_bedrock.invoke_model.side_effect = [
        ClientError(
            error_response={
                'Error': {'Code': 'ThrottlingException', 'Message': 'Rate exceeded'}},
            operation_name='InvokeModel'
        ),
        mock_response
    ]

    result = embed_text("テストテキスト")

    assert result == [0.1, 0.2, 0.3]
    assert mock_bedrock.invoke_model.call_count == 2


# エッジケース

def test_generate_s3_key_with_trailing_slash():
    """subfolderPathに末尾スラッシュがある場合のテスト"""
    from file_embedding.text_embedding_and_store_s3.main import generate_s3_key

    task = {
        "userId": "user-123",
        "folderId": "folder-456",
        "fileName": "test.txt",
        "index": 1,
        "subfolderPath": "subfolder/"  # 末尾にスラッシュ
    }

    expected_key = (
        "users/user-123/folder-456/embeddings/"
        "subfolder/test.txt/chunk1.json"
    )

    result = generate_s3_key(task)
    assert result == expected_key


@mock.patch(f"{PATCH_PATH}.datetime")
def test_update_task_status_with_jst_timezone(mock_datetime):
    """JST タイムゾーンでのステータス更新テスト"""
    from file_embedding.text_embedding_and_store_s3.main import update_task_status

    # モックのdatetimeを設定
    mock_now = datetime(2024, 1, 1, 12, 0, 0,
                        tzinfo=timezone(timedelta(hours=9)))
    mock_datetime.now.return_value = mock_now

    with mock.patch(f"{PATCH_PATH}.ddb") as mock_ddb:
        mock_ddb.put_item.return_value = {}

        update_task_status("group-123", "task-456", "DONE")

        # DynamoDBに正しいタイムスタンプが設定されることを確認
        call_args = mock_ddb.put_item.call_args[1]
        assert call_args['Item']['updatedAt']['S'] == mock_now.isoformat()
