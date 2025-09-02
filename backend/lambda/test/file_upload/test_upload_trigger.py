import json
import pytest
from unittest import mock
from file_upload.upload_trigger.main import lambda_handler


class LambdaContextMock:
    function_name = "test_function"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:region:account-id:function:test_function"
    aws_request_id = "test-request-id"


PATCH_PATH = "file_upload.upload_trigger.main"


@pytest.fixture
def s3_event():
    return {
        "Records": [
            {
                "s3": {
                    "bucket": {"name": "my-bucket"},
                    "object": {
                        "key": "users_raw_files/user123/0123456789/path/to/file.txt",
                        "size": 1024
                    }
                }
            }
        ]
    }


@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
def test_lambda_handler_success_first_upload(mock_shortuuid, mock_user_content_table, s3_event):
    mock_shortuuid.return_value = "abcd"
    mock_user_content_table.put_item.return_value = {}

    # uploadedFilesなし（初回）
    mock_user_content_table.update_item.return_value = {
        "Attributes": {
            "indexStatus": "UPLOADING"
        }
    }

    context = LambdaContextMock()
    response = lambda_handler(s3_event, context)

    assert response["statusCode"] == 200

    called_args = mock_user_content_table.put_item.call_args
    item = called_args[1]["Item"]

    expected_item = {
        "PK": "USER#user123",
        "SK": "FILE#0123456789#abcd",
        "fileName": "file.txt",
        "subfolderPath": "path/to/",
        "type": "file",
        "size": 1024,
        "status": "UPLOADED",
    }

    assert item["PK"] == expected_item["PK"]
    assert item["SK"] == expected_item["SK"]
    assert item["fileName"] == expected_item["fileName"]
    assert item["subfolderPath"] == expected_item["subfolderPath"]
    assert item["type"] == expected_item["type"]
    assert item["size"] == expected_item["size"]
    assert item["status"] == expected_item["status"]

    mock_user_content_table.put_item.assert_called_once()
    mock_user_content_table.update_item.assert_called_once()


@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
def test_lambda_handler_success_second_upload(mock_shortuuid, mock_user_content_table, s3_event):
    mock_shortuuid.return_value = "abcd"
    mock_user_content_table.put_item.return_value = {}

    # uploadedFiles = 1（2回目）
    mock_user_content_table.update_item.return_value = {
        "Attributes": {
            "indexStatus": "UPLOADING",
            "uploadedFiles": 1
        }
    }

    context = LambdaContextMock()
    response = lambda_handler(s3_event, context)

    assert response["statusCode"] == 200

    called_args = mock_user_content_table.put_item.call_args
    item = called_args[1]["Item"]

    expected_item = {
        "PK": "USER#user123",
        "SK": "FILE#0123456789#abcd",
        "fileName": "file.txt",
        "subfolderPath": "path/to/",
        "type": "file",
        "size": 1024,
        "status": "UPLOADED",
    }

    assert item["PK"] == expected_item["PK"]
    assert item["SK"] == expected_item["SK"]
    assert item["fileName"] == expected_item["fileName"]
    assert item["subfolderPath"] == expected_item["subfolderPath"]
    assert item["type"] == expected_item["type"]
    assert item["size"] == expected_item["size"]
    assert item["status"] == expected_item["status"]

    mock_user_content_table.put_item.assert_called_once()
    mock_user_content_table.update_item.assert_called_once()


@mock.patch(f"{PATCH_PATH}.user_content_table")
def test_lambda_handler_invalid_key_skipped(user_content_table):
    invalid_event = {
        "Records": [
            {
                "s3": {
                    "bucket": {"name": "my-bucket"},
                    "object": {"key": "wrong-format.txt"}
                }
            }
        ]
    }

    context = LambdaContextMock()
    response = lambda_handler(invalid_event, context)

    assert response["statusCode"] == 200
    user_content_table.put_item.assert_not_called()


@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
def test_lambda_handler_already_uploaded(mock_shortuuid, mock_user_content_table, s3_event):
    mock_shortuuid.return_value = "abcd"
    mock_user_content_table.get_item.return_value = {
        "Item": {}
    }

    context = LambdaContextMock()
    response = lambda_handler(s3_event, context)

    assert response["statusCode"] == 200

    mock_user_content_table.put_item.assert_not_called()
