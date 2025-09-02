import json
import pytest
from unittest import mock
from botocore.exceptions import ClientError
from file_upload.execute_create_index_machine.main import lambda_handler


class LambdaContextMock:
    function_name = "test_function"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:ap-northeast-1:123456789012:function:test_function"
    aws_request_id = "test-request-id"


PATCH_PATH = "file_upload.execute_create_index_machine.main"


@mock.patch(f"{PATCH_PATH}.stepfunctions")
@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.scheduler")
def test_lambda_handler_start_execution(mock_scheduler, mock_table, mock_sf):
    # 条件を満たすレコード
    event = {
        "Records": [
            {
                "eventName": "MODIFY",
                "dynamodb": {
                    "NewImage": {
                        "PK": {"S": "USER#ABC123"},
                        "SK": {"S": "FOLDER#0123456789"},
                        "folderName": {"S": "projectA"},
                        "uploadedFiles": {"N": "3"},
                        "expectedFiles": {"N": "3"},
                        "indexStatus": {"S": "WAITING"},
                        "timeoutScheduler": {"S": "test-scheduler"}
                    }
                }
            }
        ]
    }

    mock_table.update_item.return_value = {}
    mock_sf.start_execution.return_value = {
        "executionArn": "arn:aws:states:executionArn:xyz"
    }
    mock_scheduler.delete_schedule.return_value = {}

    response = lambda_handler(event, LambdaContextMock())

    mock_table.update_item.assert_called_once()
    mock_sf.start_execution.assert_called_once()
    mock_scheduler.delete_schedule.assert_called_once()
    assert response["statusCode"] == 200


@mock.patch(f"{PATCH_PATH}.stepfunctions")
@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.scheduler")
def test_lambda_handler_condition_not_met(mock_scheduler, mock_table, mock_sf):
    # アップロード数不足のためステートマシン起動されない
    event = {
        "Records": [
            {
                "eventName": "MODIFY",
                "dynamodb": {
                    "NewImage": {
                        "PK": {"S": "USER#ABC123"},
                        "SK": {"S": "FOLDER#0123456789"},
                        "folderName": {"S": "projectA"},
                        "uploadedFiles": {"N": "1"},
                        "expectedFiles": {"N": "3"},
                        "indexStatus": {"S": "WAITING"},
                        "timeoutScheduler": {"S": "test-scheduler"}
                    }
                }
            }
        ]
    }

    response = lambda_handler(event, LambdaContextMock())

    mock_table.update_item.assert_not_called()
    mock_sf.start_execution.assert_not_called()
    mock_scheduler.delete_schedule.assert_not_called()
    assert response["statusCode"] == 200


@mock.patch(f"{PATCH_PATH}.stepfunctions")
@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.scheduler")
def test_lambda_handler_already_processed(mock_scheduler, mock_table, mock_sf):
    # 既にindexStatusがWAITINGでない
    event = {
        "Records": [
            {
                "eventName": "MODIFY",
                "dynamodb": {
                    "NewImage": {
                        "PK": {"S": "USER#ABC123"},
                        "SK": {"S": "FOLDER#0123456789"},
                        "folderName": {"S": "projectA"},
                        "uploadedFiles": {"N": "3"},
                        "expectedFiles": {"N": "3"},
                        "indexStatus": {"S": "PROCESSING"},
                        "timeoutScheduler": {"S": "test-scheduler"}
                    }
                }
            }
        ]
    }

    response = lambda_handler(event, LambdaContextMock())

    mock_table.update_item.assert_not_called()
    mock_sf.start_execution.assert_not_called()
    mock_scheduler.delete_schedule.assert_not_called()
    assert response["statusCode"] == 200


@mock.patch(f"{PATCH_PATH}.stepfunctions")
@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.scheduler")
def test_lambda_handler_conditional_check_failed(mock_scheduler, mock_table, mock_sf):
    # DynamoDB 条件式失敗による例外
    event = {
        "Records": [
            {
                "eventName": "MODIFY",
                "dynamodb": {
                    "NewImage": {
                        "PK": {"S": "USER#ABC123"},
                        "SK": {"S": "FOLDER#0123456789"},
                        "folderName": {"S": "projectA"},
                        "uploadedFiles": {"N": "3"},
                        "expectedFiles": {"N": "3"},
                        "indexStatus": {"S": "WAITING"},
                        "timeoutScheduler": {"S": "test-scheduler"}
                    }
                }
            }
        ]
    }

    mock_table.update_item.side_effect = ClientError(
        error_response={
            "Error": {"Code": "ConditionalCheckFailedException"}
        },
        operation_name="UpdateItem"
    )

    response = lambda_handler(event, LambdaContextMock())

    mock_sf.start_execution.assert_not_called()
    mock_scheduler.delete_schedule.assert_not_called()
    assert response["statusCode"] == 200


@mock.patch(f"{PATCH_PATH}.stepfunctions")
@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.scheduler")
def test_lambda_handler_unexpected_error(mock_scheduler, mock_table, mock_sf):
    # その他の DynamoDB エラー
    event = {
        "Records": [
            {
                "eventName": "MODIFY",
                "dynamodb": {
                    "NewImage": {
                        "PK": {"S": "USER#ABC123"},
                        "SK": {"S": "FOLDER#0123456789"},
                        "folderName": {"S": "projectA"},
                        "uploadedFiles": {"N": "3"},
                        "expectedFiles": {"N": "3"},
                        "indexStatus": {"S": "WAITING"},
                        "timeoutScheduler": {"S": "test-scheduler"}
                    }
                }
            }
        ]
    }

    mock_table.update_item.side_effect = ClientError(
        error_response={
            "Error": {"Code": "ProvisionedThroughputExceededException"}
        },
        operation_name="UpdateItem"
    )

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 200
