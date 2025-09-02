from unittest import mock
from botocore.exceptions import ClientError
from chat.add_chat.main import lambda_handler


class LambdaContextMock:
    function_name = "test_function"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:ap-northeast-1:123456789012:function:test_function"
    aws_request_id = "test-request-id"


PATCH_PATH = "chat.add_chat.main"

# 正常系


@mock.patch(f"{PATCH_PATH}.table")
def test_lambda_success(mock_table):
    event = {
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": "ABC123"
                }
            }
        },
        "pathParameters": {
            "folderId": "0123456789"
        }
    }

    mock_table.put_item.return_value = {}

    response = lambda_handler(event, LambdaContextMock())

    mock_table.put_item.assert_called_once()
    assert response["statusCode"] == 200

# ユーザーIDがリクエストに存在しない


@mock.patch(f"{PATCH_PATH}.table")
def test_lambda_handler_user_not_exist(mock_table):
    event = {
        "requestContext": {
            "authorizer": {
                "claims": {

                }
            }
        },
        "pathParameters": {
            "folderId": "0123456789"
        }
    }

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 400

# フォルダIDがリクエストに存在しない


@mock.patch(f"{PATCH_PATH}.table")
def test_lambda_handler_folder_not_exist(mock_table):
    event = {
        "requestContext": {
            "authorizer": {

            }
        },
        "pathParameters": {
            "folderId": ""
        }
    }

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 400


# ユーザーIDとフォルダIDが空白
@mock.patch(f"{PATCH_PATH}.table")
def test_lambda_handler_user_and_folder_is_empty(mock_table):
    event = {
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": ""
                }
            }
        },
        "pathParameters": {
            "folderId": ""
        }
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 400


# dynamoDBに書き込み失敗
@mock.patch(f"{PATCH_PATH}.table")
def test_lambda_add_chat_dynamodb_error(mock_table):
    event = {
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": "ABC123"
                }
            }
        },
        "pathParameters": {
            "folderId": "0123456789"
        }
    }

    error_response = {"Error": {"Message": "DynamoDB error"}}
    operation_name = "PutItem"
    mock_table.put_item.side_effect = ClientError(
        error_response, operation_name)

    response = lambda_handler(event, LambdaContextMock())

    mock_table.put_item.assert_called_once()
    assert response["statusCode"] == 500
