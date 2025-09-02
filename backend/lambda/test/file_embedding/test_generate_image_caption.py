import os
import json
import pytest
from unittest import mock
from unittest.mock import patch, MagicMock, call
from botocore.exceptions import ClientError, BotoCoreError
import sys
from file_embedding.generate_image_caption.main import lambda_handler

PATCH_PATH = "file_embedding.generate_image_caption.main"


class LambdaContextMock:
    """Lambda Context のモック"""
    function_name = "test_image_caption_function"
    memory_limit_in_mb = 512
    invoked_function_arn = "arn:aws:lambda:ap-northeast-1:123456789:function:test_image_caption_function"
    aws_request_id = "test-request-id"


@pytest.fixture
def mock_env_vars():
    """環境変数のモック"""
    env_vars = {
        'REGION': 'ap-northeast-1',
        'TEXT_QUEUE': 'test-text-queue',
        'MODEL_ID': 'anthropic.claude-3-haiku-20240307-v1:0',
        'BUCKET': 'test-bucket',
        'ACCOUNT': '123456789'
    }
    with patch.dict(os.environ, env_vars):
        yield env_vars


@pytest.fixture
def sample_task():
    """テスト用のサンプルタスクデータ"""
    return {
        "groupId": "group-123",
        "taskId": "task-456",
        "s3ObjectKey": "original/test.pdf",
        "userId": "user-789",
        "folderId": "folder-abc",
        "folderName": "テストフォルダ",
        "subfolderPath": "subfolder/",
        "fileName": "test.pdf",
        "s3ImageObjectKey": "images/test-page-1.png",
        "index": 1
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


@pytest.fixture
def bedrock_success_response():
    """Bedrock成功レスポンスのモック"""
    return {
        "output": {
            "message": {
                "content": [
                    {
                        "text": "このページには「売上レポート」という見出しがあり、グラフと表が含まれています。"
                    }
                ]
            }
        }
    }


# 正常系テスト

@mock.patch(f"{PATCH_PATH}.sqs")
@mock.patch(f"{PATCH_PATH}.bedrock")
def test_lambda_handler_success(mock_bedrock, mock_sqs, mock_env_vars, sample_sqs_record, bedrock_success_response):
    """Lambda handler の正常系テスト"""
    # Bedrock のモック設定
    mock_response = MagicMock()
    mock_response['body'].read.return_value = json.dumps(
        bedrock_success_response).encode('utf-8')
    mock_bedrock.invoke_model.return_value = mock_response

    # SQS のモック設定
    mock_sqs.send_message.return_value = {}

    # テスト実行
    from file_embedding.generate_image_caption.main import lambda_handler  # 実際のインポートパスに変更
    response = lambda_handler(sample_sqs_record, LambdaContextMock())

    # 検証
    assert response["status"] == "success"
    assert "Caption generated and sent to TEXT_QUEUE" in response["message"]

    # Bedrock が呼ばれたことを確認
    mock_bedrock.invoke_model.assert_called_once()

    # SQS にメッセージが送信されたことを確認
    mock_sqs.send_message.assert_called_once()

    # SQS メッセージの内容を確認
    call_args = mock_sqs.send_message.call_args
    assert call_args[1]['QueueUrl'] == mock_env_vars['TEXT_QUEUE']
    message_body = json.loads(call_args[1]['MessageBody'])
    assert message_body['type'] == 'image'
    assert message_body['text'] == "このページには「売上レポート」という見出しがあり、グラフと表が含まれています。"


@mock.patch(f"{PATCH_PATH}.bedrock")
def test_build_request_body(mock_bedrock, mock_env_vars, sample_task):
    """リクエストボディ構築のテスト"""
    from file_embedding.generate_image_caption.main import build_request_body

    uri = f"s3://{mock_env_vars['BUCKET']}/{sample_task['s3ImageObjectKey']}"
    request_body = build_request_body(sample_task, uri)

    # 基本構造の確認
    assert request_body["schemaVersion"] == "messages-v1"
    assert "system" in request_body
    assert "messages" in request_body
    assert "inferenceConfig" in request_body

    # システムプロンプトの確認
    assert len(request_body["system"]) == 1
    assert "image caption creator" in request_body["system"][0]["text"]

    # メッセージ内容の確認
    message = request_body["messages"][0]
    assert message["role"] == "user"
    assert len(message["content"]) == 2

    # 画像部分の確認
    image_content = message["content"][0]
    assert image_content["image"]["format"] == "png"
    assert image_content["image"]["source"]["s3Location"]["uri"] == uri
    assert image_content["image"]["source"]["s3Location"]["bucketOwner"] == mock_env_vars['ACCOUNT']

    # テキスト部分の確認
    text_content = message["content"][1]
    assert sample_task['fileName'] in text_content["text"]
    assert sample_task['subfolderPath'] in text_content["text"]


@mock.patch(f"{PATCH_PATH}.bedrock")
def test_invoke_bedrock_with_retries_success(mock_bedrock, bedrock_success_response):
    """Bedrock呼び出しの正常系テスト"""
    from file_embedding.generate_image_caption.main import invoke_bedrock_with_retries

    # モック設定
    mock_response = MagicMock()
    mock_response['body'].read.return_value = json.dumps(
        bedrock_success_response).encode('utf-8')
    mock_bedrock.invoke_model.return_value = mock_response

    # テスト実行
    result = invoke_bedrock_with_retries({"test": "body"}, "test-key")

    # 検証
    assert result == bedrock_success_response
    mock_bedrock.invoke_model.assert_called_once()


def test_extract_caption_from_response_success(bedrock_success_response):
    """レスポンスからキャプション抽出の正常系テスト"""
    from file_embedding.generate_image_caption.main import extract_caption_from_response

    caption = extract_caption_from_response(bedrock_success_response)

    assert caption == "このページには「売上レポート」という見出しがあり、グラフと表が含まれています。"


@mock.patch(f"{PATCH_PATH}.sqs")
def test_send_caption_to_queue_success(mock_sqs, mock_env_vars, sample_task):
    """SQSキューへのメッセージ送信の正常系テスト"""
    from file_embedding.generate_image_caption.main import send_caption_to_queue

    caption = "テストキャプション"

    # テスト実行
    send_caption_to_queue(sample_task, caption)

    # 検証
    mock_sqs.send_message.assert_called_once()
    call_args = mock_sqs.send_message.call_args

    assert call_args[1]['QueueUrl'] == mock_env_vars['TEXT_QUEUE']
    message_body = json.loads(call_args[1]['MessageBody'])

    # メッセージ内容の確認
    assert message_body['text'] == caption
    assert message_body['type'] == 'image'
    assert message_body['groupId'] == sample_task['groupId']
    assert message_body['taskId'] == sample_task['taskId']


# 異常系テスト

@mock.patch(f"{PATCH_PATH}.sqs")
@mock.patch(f"{PATCH_PATH}.bedrock")
def test_lambda_handler_bedrock_error(mock_bedrock, mock_sqs, mock_env_vars, sample_sqs_record):
    """Bedrock呼び出しエラーのテスト"""
    # Bedrock のモック設定（エラーを発生させる）
    mock_bedrock.invoke_model.side_effect = ClientError(
        {'Error': {'Code': 'ValidationException', 'Message': 'Invalid input'}},
        'InvokeModel'
    )

    # テスト実行
    from file_embedding.generate_image_caption.main import lambda_handler
    response = lambda_handler(sample_sqs_record, LambdaContextMock())

    # 検証
    assert response["status"] == "error"
    assert "ValidationException" in response["message"]


@mock.patch(f"{PATCH_PATH}.bedrock")
def test_invoke_bedrock_with_retries_max_retries_exceeded(mock_bedrock):
    """Bedrockリトライ上限のテスト"""
    from file_embedding.generate_image_caption.main import invoke_bedrock_with_retries

    # すべてのリトライでエラーを発生させる
    mock_bedrock.invoke_model.side_effect = ClientError(
        {'Error': {'Code': 'ThrottlingException', 'Message': 'Rate exceeded'}},
        'InvokeModel'
    )

    # テスト実行と検証
    with pytest.raises(Exception) as exc_info:
        invoke_bedrock_with_retries({"test": "body"}, "test-key")

    assert "Failed to invoke Bedrock after 3 attempts" in str(exc_info.value)
    assert mock_bedrock.invoke_model.call_count == 3


def test_extract_caption_from_response_invalid_structure():
    """無効なレスポンス構造のテスト"""
    from file_embedding.generate_image_caption.main import extract_caption_from_response

    invalid_responses = [
        {},  # 空のレスポンス
        {"output": {}},  # messageがない
        {"output": {"message": {}}},  # contentがない
        {"output": {"message": {"content": []}}},  # contentが空
        {"output": {"message": {"content": [{}]}}},  # textがない
    ]

    for invalid_response in invalid_responses:
        with pytest.raises(ValueError) as exc_info:
            extract_caption_from_response(invalid_response)
        assert "Invalid response structure" in str(exc_info.value)


@mock.patch(f"{PATCH_PATH}.sqs")
def test_send_caption_to_queue_max_retries_exceeded(mock_sqs, mock_env_vars, sample_task):
    """SQS送信リトライ上限のテスト"""
    from file_embedding.generate_image_caption.main import send_caption_to_queue

    # すべてのリトライでエラーを発生させる
    mock_sqs.send_message.side_effect = ClientError(
        {'Error': {'Code': 'QueueDoesNotExist', 'Message': 'Queue not found'}},
        'SendMessage'
    )

    # テスト実行と検証
    with pytest.raises(Exception) as exc_info:
        send_caption_to_queue(sample_task, "test caption")

    assert "Failed to send message after 3 attempts" in str(exc_info.value)
    assert mock_sqs.send_message.call_count == 3


@mock.patch(f"{PATCH_PATH}.sqs")
@mock.patch(f"{PATCH_PATH}.bedrock")
def test_lambda_handler_invalid_json_body(mock_bedrock, mock_sqs, mock_env_vars):
    """無効なJSONボディのテスト"""
    invalid_record = {
        "Records": [
            {
                "body": "invalid json"
            }
        ]
    }

    # テスト実行
    from file_embedding.generate_image_caption.main import lambda_handler
    response = lambda_handler(invalid_record, LambdaContextMock())

    # 検証
    assert response["status"] == "error"


@mock.patch(f"{PATCH_PATH}.sqs")
@mock.patch(f"{PATCH_PATH}.bedrock")
def test_lambda_handler_missing_required_fields(mock_bedrock, mock_sqs, mock_env_vars):
    """必須フィールド不足のテスト"""
    incomplete_task = {
        "groupId": "group-123",
        # 他の必須フィールドが不足
    }

    incomplete_record = {
        "Records": [
            {
                "body": json.dumps(incomplete_task)
            }
        ]
    }

    # テスト実行
    from file_embedding.generate_image_caption.main import lambda_handler
    response = lambda_handler(incomplete_record, LambdaContextMock())

    # 検証
    assert response["status"] == "error"


# エッジケースのテスト

def test_lambda_handler_empty_records(mock_env_vars):
    """空のレコードのテスト"""
    empty_event = {"Records": []}

    from file_embedding.generate_image_caption.main import lambda_handler
    response = lambda_handler(empty_event, LambdaContextMock())

    # 空のレコードでも正常終了することを確認
    assert response["status"] == "success"


@mock.patch(f"{PATCH_PATH}.bedrock")
def test_invoke_bedrock_with_retries_success_after_failures(mock_bedrock, bedrock_success_response):
    """一度失敗してから成功するケースのテスト"""
    from file_embedding.generate_image_caption.main import invoke_bedrock_with_retries

    # 最初は失敗、2回目で成功
    mock_response = MagicMock()
    mock_response['body'].read.return_value = json.dumps(
        bedrock_success_response).encode('utf-8')

    mock_bedrock.invoke_model.side_effect = [
        ClientError({'Error': {'Code': 'ThrottlingException'}}, 'InvokeModel'),
        mock_response
    ]

    # テスト実行
    result = invoke_bedrock_with_retries({"test": "body"}, "test-key")

    # 検証
    assert result == bedrock_success_response
    assert mock_bedrock.invoke_model.call_count == 2


@mock.patch(f"{PATCH_PATH}.sqs")
def test_send_caption_to_queue_success_after_failures(mock_sqs, mock_env_vars, sample_task):
    """一度失敗してから成功するケースのテスト"""
    from file_embedding.generate_image_caption.main import send_caption_to_queue

    # 最初は失敗、2回目で成功
    mock_sqs.send_message.side_effect = [
        ClientError({'Error': {'Code': 'ThrottlingException'}}, 'SendMessage'),
        {}
    ]

    # テスト実行（例外が発生しないことを確認）
    send_caption_to_queue(sample_task, "test caption")

    # 検証
    assert mock_sqs.send_message.call_count == 2
