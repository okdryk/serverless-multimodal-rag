from unittest import mock
from botocore.exceptions import ClientError
from chat.delete_folder.main import lambda_handler


class LambdaContextMock:
    function_name = "test_function"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:ap-northeast-1:123456789012:function:test_function"
    aws_request_id = "test-request-id"


PATCH_PATH = "chat.delete_folder.main"

# 正常系


@mock.patch(f"{PATCH_PATH}.delete_objects_with_prefix")
@mock.patch(f"{PATCH_PATH}.table")
def test_lambda_success(mock_table, mock_delete_s3):
    event = {
        "requestContext": {
            "authorizer": {
                "claims": {"sub": "user123"}
            }
        },
        "pathParameters": {
            "folderId": "folder789"
        }
    }

    mock_table.query.side_effect = [
        {"Items": [{"PK": "USER#user123", "SK": "FOLDER#folder789"}]},
        {"Items": [{"PK": "USER#user123", "SK": "FILE#folder789"}]},
        {"Items": [{"PK": "USER#user123", "SK": "CHAT#folder789"}]}
    ]

    mock_batch_writer = mock.MagicMock()
    mock_table.batch_writer.return_value.__enter__.return_value = mock_batch_writer

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 200
    assert mock_table.query.call_count == 3
    assert mock_batch_writer.delete_item.call_count == 3
    assert mock_delete_s3.call_count == 2


def test_missing_user_id():
    event = {
        "requestContext": {
            "authorizer": {
                "claims": {}  # subがない
            }
        },
        "pathParameters": {
            "folderId": "folder123"
        }
    }

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 400
    assert "Missing required parameter" in response["body"]


def test_missing_folder_id():
    event = {
        "requestContext": {
            "authorizer": {
                "claims": {"sub": "user123"}
            }
        },
        "pathParameters": {}
    }

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 400


@mock.patch(f"{PATCH_PATH}.table")
def test_dynamodb_delete_failure(mock_table):
    event = {
        "requestContext": {
            "authorizer": {
                "claims": {"sub": "user123"}
            }
        },
        "pathParameters": {
            "folderId": "folder123"
        }
    }

    mock_table.query.side_effect = [
        {"Items": [{"PK": "USER#user123", "SK": "FOLDER#folder123"}]},
        {"Items": []},
        {"Items": []}
    ]

    mock_batch_writer = mock.MagicMock()
    mock_batch_writer.delete_item.side_effect = ClientError(
        error_response={"Error": {"Message": "DynamoDB delete error"}},
        operation_name="DeleteItem"
    )
    mock_table.batch_writer.return_value.__enter__.return_value = mock_batch_writer

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 500
    assert "Failed to delete chat" in response["body"]


@mock.patch(f"{PATCH_PATH}.delete_objects_with_prefix")
@mock.patch(f"{PATCH_PATH}.table")
def test_s3_delete_failure(mock_table, mock_delete_s3):
    event = {
        "requestContext": {
            "authorizer": {
                "claims": {"sub": "user123"}
            }
        },
        "pathParameters": {
            "folderId": "folder123"
        }
    }

    mock_table.query.side_effect = [
        {"Items": [{"PK": "USER#user123", "SK": "FOLDER#folder123"}]},
        {"Items": []},
        {"Items": []}
    ]
    mock_batch_writer = mock.MagicMock()
    mock_table.batch_writer.return_value.__enter__.return_value = mock_batch_writer

    mock_delete_s3.side_effect = ClientError(
        error_response={"Error": {"Message": "S3 delete error"}},
        operation_name="DeleteObjects"
    )

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 500
    assert "Failed to delete objects" in response["body"]
