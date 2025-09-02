import pytest
from unittest import mock
from botocore.exceptions import ClientError
from chat.get_all_folders.main import lambda_handler


class LambdaContextMock:
    function_name = "test_function"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:ap-northeast-1:123456789012:function:test_function"
    aws_request_id = "test-request-id"


PATCH_PATH = "chat.get_all_folders.main"

# 正常系


@mock.patch(f"{PATCH_PATH}.table")
def test_lambda_handler_success(mock_table):
    mock_table.query.return_value = {
        "Items": [
            {
                "PK": "USER#ABC123",
                "SK": "FOLDER#001",
                "folderName": "Test Folder",
                "indexStatus": "indexed",
                "folderSize": 100,
                "created": "2024-01-01T00:00:00Z"
            },
            {
                "PK": "USER#ABC123",
                "SK": "CHAT#001#chat1",
                "created": "2024-01-02T00:00:00Z"
            },
            {
                "PK": "USER#ABC123",
                "SK": "CHAT#001#chat2",
                "created": "2024-01-03T00:00:00Z"
            },
            {
                "PK": "USER#ABC123",
                "SK": "FILE#001#file1",
                "fileName": "file1.txt",
                "subfolderPath": "path/to/",
                "fileaSize": 1024,
                "created": "2024-01-04T00:00:00Z"
            },
            {
                "PK": "USER#ABC123",
                "SK": "FILE#001#file2",
                "fileName": "file1.txt",
                "subfolderPath": "path/to/hoge/",
                "fileaSize": 1024,
                "created": "2024-01-04T00:00:00Z"
            }
        ]
    }

    event = {
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": "ABC123"
                }
            }
        }
    }

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 200
    body = response["body"]
    assert "Test Folder" in body
    assert "chat1" in body and "chat2" in body

# ユーザーIDがない


def test_lambda_handler_missing_user_id():
    event = {
        "requestContext": {
            "authorizer": {
                "claims": {}
            }
        }
    }

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 400
    assert "Missing required parameter" in response["body"]

# requestContext 自体が無い


def test_lambda_handler_missing_request_context():
    event = {}

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 400

# DynamoDB query 失敗時


@mock.patch(f"{PATCH_PATH}.table")
def test_lambda_handler_dynamodb_error(mock_table):
    event = {
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": "ABC123"
                }
            }
        }
    }

    mock_table.query.side_effect = ClientError(
        error_response={"Error": {"Message": "Query failed"}},
        operation_name="Query"
    )

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 500
    assert "Internal server error" in response["body"]
