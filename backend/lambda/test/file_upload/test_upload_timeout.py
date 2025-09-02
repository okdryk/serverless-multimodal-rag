import json
import pytest
from unittest import mock
from file_upload.upload_timeout.main import lambda_handler


class LambdaContextMock:
    function_name = "test_function"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:region:account-id:function:test_function"
    aws_request_id = "test-request-id"


PATCH_PATH = "file_upload.upload_timeout.main"


@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.user_content_table")
def test_upload_timeout(mock_table, mock_s3):
    event = json.dumps({
        "userId": "user-123",
        "folderId": "folder-456",
    })
    mock_s3.get_paginator.return_value.paginate.return_value = []
