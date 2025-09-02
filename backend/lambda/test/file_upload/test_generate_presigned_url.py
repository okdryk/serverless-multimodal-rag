import os
import json
import pytest
from unittest import mock
from file_upload.generate_presigned_url.main import lambda_handler


class LambdaContextMock:
    function_name = "test_function"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:region:account-id:function:test_function"
    aws_request_id = "test-request-id"


PATCH_PATH = "file_upload.generate_presigned_url.main"


# 正常系: presigned URL 生成
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
@mock.patch(f"{PATCH_PATH}.shortuuid.ShortUUID.random")
@mock.patch(f"{PATCH_PATH}.scheduler")
def test_generate_presigned_urls(mock_scheduler, mock_shortuuid, mock_uuid, mock_table, mock_s3):
    mock_shortuuid.return_value = "abcd"
    mock_uuid.return_value = "0123456789"
    mock_s3.list_objects_v2.return_value = {}  # フォルダ存在しない
    mock_s3.generate_presigned_url.return_value = "https://example.com/presigned-url"
    mock_table.put_item.return_value = {}
    mock_scheduler.create_schedule.return_value = {}

    event = {
        "requestContext": {
            "authorizer": {"claims": {"sub": "user-123"}}
        },
        "body": json.dumps(
            {
                "files": [
                    {"name": "project1/file1.pdf", "size": 1024},
                    {"name": "project1/file2.docx", "size": 2048},
                    {"name": "project1/file3.pptx", "size": 3072},
                    {"name": "project1/file4.xlsx", "size": 4096},
                    {"name": "project1/フォルダ/file5.md", "size": 5120},
                    {"name": "project1/sub/abcd/テキストファイル.txt", "size": 6144},
                ]
            }
        )

    }

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 200

    body = json.loads(response["body"])
    assert body["folderNameSuffix"] == "project1"
    assert len(body["uploadDatas"]) == 6
    assert body["uploadDatas"][0]["uploadFilePath"] == "users_raw_files/user-123/0123456789/file1.pdf"
    assert body["uploadDatas"][0]["presignedUrl"] == "https://example.com/presigned-url"

# フォルダが存在する場合：suffix 付与されるか


@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.shortuuid.ShortUUID.random")
@mock.patch(f"{PATCH_PATH}.scheduler")
def test_existing_folder_adds_suffix(mock_scheduler, mock_shortuuid,  mock_table, mock_s3):
    mock_shortuuid.return_value = "abcd"

    mock_s3.list_objects_v2.side_effect = [{"Contents": [{}]}, {}]  # 存在→未存在
    mock_s3.generate_presigned_url.return_value = "https://example.com/presigned-url"
    mock_table.put_item.return_value = {}
    mock_scheduler.create_schedule.return_value = {}

    event = {
        "requestContext": {
            "authorizer": {"claims": {"sub": "user-456"}}
        },
        "body": json.dumps({
            "files": [{"name": "projectX/file1.txt", "size": 2048}]
        })
    }

    response = lambda_handler(event, LambdaContextMock())
    body = json.loads(response["body"])

    assert response["statusCode"] == 200
    assert body["folderNameSuffix"] == "projectX-abcd"

# 未対応拡張子があるとスキップされるか


@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.shortuuid.ShortUUID.random")
@mock.patch(f"{PATCH_PATH}.scheduler")
def test_unsupported_extension_skipped(mock_scheduler, mock_shortuuid, mock_table, mock_s3):
    mock_shortuuid.return_value = "abcd"
    mock_s3.list_objects_v2.return_value = {}
    mock_s3.generate_presigned_url.return_value = "https://example.com/presigned-url"
    mock_table.put_item.return_value = {}
    mock_scheduler.create_schedule.return_value = {}

    event = {
        "requestContext": {
            "authorizer": {"claims": {"sub": "user-789"}}
        },
        "body": json.dumps({
            "files": [
                {"name": "proj/file1.txt", "size": 1000},
                {"name": "proj/file2.exe", "size": 2000}
            ]
        })
    }

    response = lambda_handler(event, LambdaContextMock())
    body = json.loads(response["body"])

    assert response["statusCode"] == 200
    assert len(body["uploadDatas"]) == 1
    assert len(body["skippedFiles"]) == 1
    assert "Unsupported file type" in body["skippedFiles"][0]["reason"]

# 1GB以上のファイルをスキップ


@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.shortuuid.ShortUUID.random")
@mock.patch(f"{PATCH_PATH}.scheduler")
def test_large_file_skipped(mock_scheduler, mock_shortuuid, mock_table, mock_s3):
    mock_shortuuid.return_value = "abcd"
    mock_s3.list_objects_v2.return_value = {}
    mock_s3.generate_presigned_url.return_value = "https://example.com/presigned-url"
    mock_table.put_item.return_value = {}
    mock_scheduler.create_schedule.return_value = {}

    too_big = 1 * 1024 * 1024 * 1024 + 1  # 1GB+1B
    event = {
        "requestContext": {
            "authorizer": {"claims": {"sub": "user-999"}}
        },
        "body": json.dumps({
            "files": [{"name": "bigproject/file1.pdf", "size": too_big}],
        })
    }

    response = lambda_handler(event, LambdaContextMock())
    body = json.loads(response["body"])

    assert response["statusCode"] == 200
    assert len(body["uploadDatas"]) == 0
    assert body["skippedFiles"][0]["reason"] == "File size exceeds limit"


@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.shortuuid.ShortUUID.random")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
@mock.patch(f"{PATCH_PATH}.scheduler")
def test_dynamodb_items_inserted(mock_scheduler, mock_uuid, mock_random, mock_table, mock_s3):
    # 事前に生成されるUUIDのモック
    mock_random.return_value = "abcd"
    mock_uuid.side_effect = ["folder-uuid",  "chat-uuid"]

    mock_s3.list_objects_v2.return_value = {}
    mock_s3.generate_presigned_url.return_value = "https://example.com/presigned-url"
    mock_table.put_item.return_value = {}
    mock_scheduler.create_schedule.return_value = {}

    # DynamoDBのput_item呼び出し内容を記録
    put_calls = []

    def capture_put_item(Item):
        put_calls.append(Item)
        return {}

    mock_table.put_item.side_effect = capture_put_item

    event = {
        "requestContext": {
            "authorizer": {"claims": {"sub": "user-321"}}
        },
        "body": json.dumps({
            "files": [{"name": "projectY/file1.pdf", "size": 1000}]
        })
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 200
    assert len(put_calls) == 2  # folder item + chat item

    folder_item = next(item for item in put_calls if item["type"] == "folder")
    chat_item = next(item for item in put_calls if item["type"] == "chat")

    # ✅ folder item の中身確認
    assert folder_item["PK"] == "USER#user-321"
    assert folder_item["SK"] == "FOLDER#folder-uuid"
    assert folder_item["type"] == "folder"
    assert folder_item["folderName"] == "projectY"
    assert folder_item["s3path"] == "s3://test-bucket/projectY"
    assert folder_item["uploadStatus"] == "UPLOADING"
    assert folder_item["uploadedFiles"] == 0
    assert folder_item["expectedFiles"] == 1
    assert folder_item["timeoutScheduler"] == "invoke-timeout-folder-uuid-abcd"
    assert folder_item["folderSize"] == 1000

    # ✅ chat item の中身確認
    assert chat_item["PK"] == "USER#user-321"
    assert chat_item["SK"] == "CHAT#folder-uuid#chat-uuid"
    assert chat_item["folderId"] == "folder-uuid"
    assert chat_item["folderName"] == "projectY"
    assert chat_item["messages"] == []


# allObjects.jsonlの確認
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
@mock.patch(f"{PATCH_PATH}.shortuuid.ShortUUID.random")
@mock.patch(f"{PATCH_PATH}.scheduler")
def test_generate_presigned_urls(mock_scheduler, mock_shortuuid, mock_uuid, mock_table, mock_s3):
    mock_shortuuid.return_value = "abcd"
    mock_uuid.return_value = "0123456789"
    mock_s3.list_objects_v2.return_value = {}  # フォルダ存在しない
    mock_s3.generate_presigned_url.return_value = "https://example.com/presigned-url"
    mock_s3.put_object.return_value = {}
    mock_table.put_item.return_value = {}
    mock_scheduler.create_schedule.return_value = {}

    event = {
        "requestContext": {
            "authorizer": {"claims": {"sub": "user-123"}}
        },
        "body": json.dumps({
            "files": [
                {"name": "project1/file1.pdf", "size": 1024},
                {"name": "project1/フォルダ/file5.md", "size": 2048},
                {"name": "project1/sub/xyz/ファイル.xlsx", "size": 3072},
            ]
        })
    }

    expected_json = [{
        "s3ObjectKey": "users_raw_files/user-123/0123456789/file1.pdf",
        "folderName": "project1",
        "subfolderPath": "",
        "fileName": "file1.pdf",
        "contentLength": 1024,
        "contentType": "application/pdf",
        "fileExtension": ".pdf"
    },
        {
        "s3ObjectKey": "users_raw_files/user-123/0123456789/フォルダ/file5.md",
        "folderName": "project1",
        "subfolderPath": "フォルダ/",
        "fileName": "file5.md",
        "contentLength": 2048,
        "contentType": "application/octet-stream",
        "fileExtension": ".md"
    },
        {
        "s3ObjectKey": "users_raw_files/user-123/0123456789/sub/xyz/ファイル.xlsx",
        "folderName": "project1",
        "subfolderPath": "sub/xyz/",
        "fileName": "ファイル.xlsx",
        "contentLength": 3072,
        "contentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "fileExtension": ".xlsx"
    }]

    expected_all_objects_jsonl = ""
    for obj in expected_json:
        expected_all_objects_jsonl += json.dumps(obj,
                                                 ensure_ascii=False) + "\n"

    expected_all_objects_jsonl = expected_all_objects_jsonl[:-1]

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 200
    mock_s3.put_object.assert_called_once()
    args, kwargs = mock_s3.put_object.call_args
    assert kwargs["Bucket"] == "test-bucket"
    assert kwargs["Key"] == "users/user-123/0123456789/allObjects.jsonl"
    assert kwargs["Body"].decode("utf-8") == expected_all_objects_jsonl
    print(expected_all_objects_jsonl)


# EventBridge Schedulerの確認
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.user_content_table")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
@mock.patch(f"{PATCH_PATH}.shortuuid.ShortUUID.random")
@mock.patch(f"{PATCH_PATH}.scheduler")
def test_generate_presigned_urls(mock_scheduler, mock_shortuuid, mock_uuid, mock_table, mock_s3):
    mock_shortuuid.return_value = "abcd"
    mock_uuid.return_value = "0123456789"
    mock_s3.list_objects_v2.return_value = {}  # フォルダ存在しない
    mock_s3.generate_presigned_url.return_value = "https://example.com/presigned-url"
    mock_table.put_item.return_value = {}
    mock_scheduler.create_schedule.return_value = {}

    event = {
        "requestContext": {
            "authorizer": {"claims": {"sub": "user-123"}}
        },
        "body": json.dumps(
            {
                "files": [
                    {"name": "project1/file1.pdf", "size": 1024},
                    {"name": "project1/file2.docx", "size": 2048},
                    {"name": "project1/file3.pptx", "size": 3072},
                    {"name": "project1/file4.xlsx", "size": 4096},
                    {"name": "project1/フォルダ/file5.md", "size": 5120},
                    {"name": "project1/sub/abcd/テキストファイル.txt", "size": 6144},
                ]
            }
        )

    }

    response = lambda_handler(event, LambdaContextMock())
    assert response["statusCode"] == 200
    mock_scheduler.create_schedule.assert_called_once()
