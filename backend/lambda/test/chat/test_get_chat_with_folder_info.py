import json
from unittest import mock
from botocore.exceptions import ClientError
from chat.get_chat_with_folder_info.main import lambda_handler


class LambdaContextMock:
    function_name = "test_function"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:ap-northeast-1:123456789012:function:test_function"
    aws_request_id = "test-request-id"


PATCH_PATH = "chat.get_chat_with_folder_info.main"


# 正常系
@mock.patch(f"{PATCH_PATH}.table")
def test_lambda_success(mock_table):
    user_id = "user123"
    folder_id = "folder123"
    chat_id = "chat2"

    mock_table.get_item.side_effect = [
        {
            "Item": {
                "PK": f"USER#{user_id}",
                "SK": f"CHAT#{folder_id}#{chat_id}",
                "created": "2024-01-03T00:00:00Z",
                "messages": [{"text": "Hello"}]
            }
        },
        {
            "Item": {
                "PK": f"USER#{user_id}",
                "SK": f"FOLDER#{folder_id}",
                "folderName": "Test Folder",
                "folderSize": 2048,
                "created": "2024-01-01T00:00:00Z"
            }
        }
    ]

    # DynamoDB query のモック（チャット一覧とファイル一覧）
    mock_table.query.side_effect = [
        {
            "Items": [
                {
                    "PK": f"USER#{user_id}",
                    "SK": f"CHAT#{folder_id}#chat1",
                    "created": "2024-01-02T00:00:00Z"
                },
                {
                    "PK": f"USER#{user_id}",
                    "SK": f"CHAT#{folder_id}#chat2",
                    "created": "2024-01-03T00:00:00Z"
                }
            ]
        },
        {
            "Items": [
                {
                    "PK": f"USER#{user_id}",
                    "SK": f"FILE#{folder_id}#file1",
                    "fileName": "file1.txt",
                    "subfolderPath": "path/to/",
                    "fileSize": 1024,
                    "created": "2024-01-04T00:00:00Z"
                },
                {
                    "PK": f"USER#{user_id}",
                    "SK": f"FILE#{folder_id}#file2",
                    "fileName": "file2.txt",
                    "subfolderPath": "path/to/hoge/",
                    "fileSize": 1024,
                    "created": "2024-01-04T00:00:00Z"
                }
            ]
        }
    ]

    event = {
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": user_id
                }
            }
        },
        "pathParameters": {
            "folderId": folder_id,
            "chatId": chat_id
        }
    }

    response = lambda_handler(event, LambdaContextMock())
    body = json.loads(response["body"])

    # 期待される結果
    expected_chats = [
        {"chatId": "chat2", "created": "2024-01-03T00:00:00Z"},
        {"chatId": "chat1", "created": "2024-01-02T00:00:00Z"}
    ]

    expected_files = [
        {
            "fileId": "file1",
            "fileName": "file1.txt",
            "subfolderPath": "path/to/",
            "fileSize": 1024,
            "created": "2024-01-04T00:00:00Z"
        },
        {
            "fileId": "file2",
            "fileName": "file2.txt",
            "subfolderPath": "path/to/hoge/",
            "fileSize": 1024,
            "created": "2024-01-04T00:00:00Z"
        }
    ]

    assert response["statusCode"] == 200
    assert body["chatId"] == chat_id
    assert body["created"] == "2024-01-03T00:00:00Z"
    assert body["messages"] == [{"text": "Hello"}]
    assert body["folder"]["folderId"] == folder_id
    assert body["folder"]["folderName"] == "Test Folder"
    assert body["folder"]["folderSize"] == 2048
    assert body["folder"]["created"] == "2024-01-01T00:00:00Z"
    assert body["folder"]["chats"] == expected_chats
    assert body["folder"]["files"] == expected_files


# チャットが見つからない場合
@mock.patch(f"{PATCH_PATH}.table")
def test_chat_not_found(mock_table):
    user_id = "user123"
    folder_id = "folder123"

    mock_table.get_item.side_effect = [
        {
            "Item": {}
        },
        {
            "Item": {
                "PK": f"USER#{user_id}",
                "SK": f"FOLDER#{folder_id}",
                "folderName": "Test Folder",
                "folderSize": 2048,
                "created": "2024-01-01T00:00:00Z"
            }
        }
    ]

    mock_table.query.side_effect = [
        {
            "Items": [
                {
                    "PK": f"USER#{user_id}",
                    "SK": f"CHAT#{folder_id}#chat1",
                    "created": "2024-01-02T00:00:00Z"
                },
                {
                    "PK": f"USER#{user_id}",
                    "SK": f"CHAT#{folder_id}#chat2",
                    "created": "2024-01-03T00:00:00Z"
                }
            ]
        },
        {
            "Items": [
                {
                    "PK": f"USER#{user_id}",
                    "SK": f"FILE#{folder_id}#file1",
                    "fileName": "file1.txt",
                    "subfolderPath": "path/to/",
                    "fileSize": 1024,
                    "created": "2024-01-04T00:00:00Z"
                },
                {
                    "PK": f"USER#{user_id}",
                    "SK": f"FILE#{folder_id}#file2",
                    "fileName": "file2.txt",
                    "subfolderPath": "path/to/hoge/",
                    "fileSize": 1024,
                    "created": "2024-01-04T00:00:00Z"
                }
            ]
        }
    ]

    event = {
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": "USER123"
                }
            }
        },
        "pathParameters": {
            "folderId": "FOLDER1",
            "chatId": "CHAT1"
        }
    }

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 404
    assert "Chat not found" in response["body"]


# フォルダが見つからない場合
@mock.patch(f"{PATCH_PATH}.table")
def test_folder_not_found(mock_table):
    user_id = "user123"
    folder_id = "folder123"
    chat_id = "chat2"

    mock_table.get_item.side_effect = [
        {
            "Item": {
                "PK": f"USER#{user_id}",
                "SK": f"CHAT#{folder_id}#{chat_id}",
                "created": "2024-01-03T00:00:00Z",
                "messages": [{"text": "Hello"}]
            }
        },
        {
            "Item": {}
        }
    ]

    # DynamoDB query のモック（チャット一覧とファイル一覧）
    mock_table.query.side_effect = [
        {
            "Items": [
                {
                    "PK": f"USER#{user_id}",
                    "SK": f"CHAT#{folder_id}#chat1",
                    "created": "2024-01-02T00:00:00Z"
                },
                {
                    "PK": f"USER#{user_id}",
                    "SK": f"CHAT#{folder_id}#chat2",
                    "created": "2024-01-03T00:00:00Z"
                }
            ]
        },
        {
            "Items": [
                {
                    "PK": f"USER#{user_id}",
                    "SK": f"FILE#{folder_id}#file1",
                    "fileName": "file1.txt",
                    "subfolderPath": "path/to/",
                    "fileSize": 1024,
                    "created": "2024-01-04T00:00:00Z"
                },
                {
                    "PK": f"USER#{user_id}",
                    "SK": f"FILE#{folder_id}#file2",
                    "fileName": "file2.txt",
                    "subfolderPath": "path/to/hoge/",
                    "fileSize": 1024,
                    "created": "2024-01-04T00:00:00Z"
                }
            ]
        }
    ]

    event = {
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": user_id
                }
            }
        },
        "pathParameters": {
            "folderId": folder_id,
            "chatId": chat_id
        }
    }

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 404
    assert "Folder not found" in response["body"]


# DynamoDB で例外が発生した場合
@mock.patch(f"{PATCH_PATH}.table")
def test_dynamodb_error(mock_table):
    user_id = "user123"
    folder_id = "folder123"
    chat_id = "chat2"

    mock_table.get_item.side_effect = ClientError(
        error_response={
            'Error': {'Code': 'ValidationException', 'Message': 'Some error'}},
        operation_name='GetItem'
    )

    event = {
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": user_id
                }
            }
        },
        "pathParameters": {
            "folderId": folder_id,
            "chatId": chat_id
        }
    }

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 500
