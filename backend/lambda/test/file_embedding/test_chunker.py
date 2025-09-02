import os
import json
import pytest
from unittest import mock
from unittest.mock import MagicMock, patch, call
import tempfile
import shutil
from io import BytesIO
from file_embedding.chunker.main import lambda_handler


class LambdaContextMock:
    function_name = "test_function"
    memory_limit_in_mb = 128
    invoked_function_arn = "arn:aws:lambda:region:account-id:function:test_function"
    aws_request_id = "test-request-id"


@pytest.fixture(autouse=True)
def set_env(monkeypatch):
    monkeypatch.setenv("BUCKET", "test-bucket")
    monkeypatch.setenv(
        "TEXT_QUEUE", "https://sqs.test-region.amazonaws.com/test-account/text-queue")
    monkeypatch.setenv(
        "IMAGE_QUEUE", "https://sqs.test-region.amazonaws.com/test-account/image-queue")
    monkeypatch.setenv("MAX_CHUNK_SIZE", "700")


@pytest.fixture
def mock_temp_dir():
    """テスト用の一時ディレクトリを作成"""
    temp_dir = tempfile.mkdtemp()
    yield temp_dir
    shutil.rmtree(temp_dir)


PATCH_PATH = "file_embedding.chunker.main"


# 正常系: PDF処理
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.sqs")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
@mock.patch(f"{PATCH_PATH}.extract_text_from_pdf")
@mock.patch(f"{PATCH_PATH}.chunk_text_by_sentence")
@mock.patch(f"{PATCH_PATH}.extract_images")
def test_pdf_processing_success(mock_extract_images, mock_chunk_text, mock_extract_text,
                                mock_uuid, mock_sqs, mock_s3):
    # モックの設定
    mock_uuid.side_effect = ["group-123", "task-1", "task-2"]
    mock_extract_text.return_value = "Sample PDF text content"
    mock_chunk_text.return_value = ["Chunk 1", "Chunk 2"]
    mock_extract_images.return_value = False
    mock_s3.download_file.return_value = None
    mock_sqs.send_message.return_value = {}

    event = {
        "s3ObjectKey": "users_raw_files/user-123/folder-456/test.pdf",
        "userId": "user-123",
        "folderId": "folder-456",
        "folderName": "Test Folder",
        "fileExtension": ".pdf"
    }

    response = lambda_handler(event, LambdaContextMock())

    # アサーション
    assert response["status"] == "success"
    assert response["userId"] == "user-123"
    assert response["folderId"] == "folder-456"
    assert response["fileName"] == "test.pdf"
    assert response["totalChunks"] == 2

    # S3ダウンロードが呼び出されたか
    mock_s3.download_file.assert_called_once_with(
        "test-bucket", event["s3ObjectKey"], "/tmp/test.pdf")

    # SQSメッセージが正しく送信されたか
    assert mock_sqs.send_message.call_count == 2


# 正常系: DOCX処理
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.sqs")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
@mock.patch(f"{PATCH_PATH}.extract_text_from_docx")
@mock.patch(f"{PATCH_PATH}.chunk_text_by_sentence")
@mock.patch(f"{PATCH_PATH}.extract_images")
def test_docx_processing_success(mock_extract_images, mock_chunk_text, mock_extract_text,
                                 mock_uuid, mock_sqs, mock_s3):
    mock_uuid.side_effect = ["group-456", "task-3"]
    mock_extract_text.return_value = "Sample DOCX content"
    mock_chunk_text.return_value = ["DOCX chunk"]
    mock_extract_images.return_value = False
    mock_s3.download_file.return_value = None

    event = {
        "s3ObjectKey": "users_raw_files/user-123/folder-456/document.docx",
        "userId": "user-123",
        "folderId": "folder-456",
        "folderName": "Test Folder",
        "fileExtension": ".docx"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["status"] == "success"
    assert response["totalChunks"] == 1
    mock_extract_text.assert_called_once_with("/tmp/document.docx")


# 正常系: Markdown処理
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.sqs")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
@mock.patch(f"{PATCH_PATH}.extract_text_from_md")
@mock.patch(f"{PATCH_PATH}.extract_images")
def test_md_processing_success(mock_extract_images, mock_extract_text, mock_uuid, mock_sqs, mock_s3):
    mock_uuid.side_effect = ["group-789", "task-4", "task-5"]
    mock_extract_text.return_value = ["Section 1", "Section 2"]
    mock_extract_images.return_value = False
    mock_s3.download_file.return_value = None

    event = {
        "s3ObjectKey": "users_raw_files/user-123/folder-456/readme.md",
        "userId": "user-123",
        "folderId": "folder-456",
        "folderName": "Test Folder",
        "fileExtension": ".md"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["status"] == "success"
    assert response["totalChunks"] == 2
    mock_extract_text.assert_called_once_with("/tmp/readme.md")


# 正常系: 画像抽出ありのケース
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.sqs")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
@mock.patch(f"{PATCH_PATH}.extract_text_from_pdf")
@mock.patch(f"{PATCH_PATH}.chunk_text_by_sentence")
@mock.patch(f"{PATCH_PATH}.extract_images")
@mock.patch(f"{PATCH_PATH}.upload_images_to_s3_and_send_sqs")
def test_pdf_with_images_processing(mock_upload_images, mock_extract_images, mock_chunk_text,
                                    mock_extract_text, mock_uuid, mock_sqs, mock_s3):
    mock_uuid.side_effect = ["group-999", "task-6"]
    mock_extract_text.return_value = "PDF with images"
    mock_chunk_text.return_value = ["Text chunk"]
    mock_extract_images.return_value = True
    mock_upload_images.return_value = 3  # 1テキストチャンク + 2画像
    mock_s3.download_file.return_value = None

    event = {
        "s3ObjectKey": "users_raw_files/user-123/folder-456/slides.pdf",
        "userId": "user-123",
        "folderId": "folder-456",
        "folderName": "Test Folder",
        "fileExtension": ".pdf"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["status"] == "success"
    assert response["totalChunks"] == 3
    mock_upload_images.assert_called_once()


# 異常系: S3ダウンロード失敗
@mock.patch(f"{PATCH_PATH}.s3")
def test_s3_download_failure(mock_s3):
    mock_s3.download_file.side_effect = Exception("S3 download failed")

    event = {
        "s3ObjectKey": "users_raw_files/user-123/folder-456/test.pdf",
        "userId": "user-123",
        "folderId": "folder-456",
        "folderName": "Test Folder",
        "fileExtension": ".pdf"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["status"] == "error"
    assert "Failed to download file from S3" in response["message"]
    assert response["userId"] == "user-123"


# 異常系: ファイル読み取り失敗
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.extract_text_from_pdf")
def test_file_processing_failure(mock_extract_text, mock_s3):
    mock_s3.download_file.return_value = None
    mock_extract_text.side_effect = Exception("PDF parsing failed")

    event = {
        "s3ObjectKey": "users_raw_files/user-123/folder-456/corrupted.pdf",
        "userId": "user-123",
        "folderId": "folder-456",
        "folderName": "Test Folder",
        "fileExtension": ".pdf"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["status"] == "error"
    assert "Failed to read the downloaded file" in response["message"]


# 正常系: TXT処理
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.sqs")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
@mock.patch(f"{PATCH_PATH}.chunk_text_by_sentence")
@mock.patch(f"{PATCH_PATH}.extract_images")
@mock.patch("builtins.open", mock.mock_open(read_data="Sample text file content"))
def test_txt_processing_success(mock_extract_images, mock_chunk_text, mock_uuid, mock_sqs, mock_s3):
    mock_uuid.side_effect = ["group-txt", "task-txt"]
    mock_chunk_text.return_value = ["Text content"]
    mock_extract_images.return_value = False
    mock_s3.download_file.return_value = None

    event = {
        "s3ObjectKey": "users_raw_files/user-123/folder-456/sample.txt",
        "userId": "user-123",
        "folderId": "folder-456",
        "folderName": "Test Folder",
        "fileExtension": ".txt"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["status"] == "success"
    assert response["totalChunks"] == 1


# 正常系: サポートされていない拡張子
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.sqs")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
@mock.patch(f"{PATCH_PATH}.extract_images")
def test_unsupported_file_extension(mock_extract_images, mock_uuid, mock_sqs, mock_s3):
    mock_uuid.return_value = "group-unsupported"
    mock_extract_images.return_value = False
    mock_s3.download_file.return_value = None

    event = {
        "s3ObjectKey": "users_raw_files/user-123/folder-456/file.unknown",
        "userId": "user-123",
        "folderId": "folder-456",
        "folderName": "Test Folder",
        "fileExtension": ".unknown"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["status"] == "success"
    assert response["totalChunks"] == 0  # チャンクなし


# SQSメッセージの内容をテスト
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.sqs")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
@mock.patch(f"{PATCH_PATH}.extract_text_from_pdf")
@mock.patch(f"{PATCH_PATH}.chunk_text_by_sentence")
@mock.patch(f"{PATCH_PATH}.extract_images")
def test_sqs_message_content(mock_extract_images, mock_chunk_text, mock_extract_text,
                             mock_uuid, mock_sqs, mock_s3):
    mock_uuid.side_effect = ["group-msg", "task-msg"]
    mock_extract_text.return_value = "Test content"
    mock_chunk_text.return_value = ["Test chunk"]
    mock_extract_images.return_value = False
    mock_s3.download_file.return_value = None

    event = {
        "s3ObjectKey": "users_raw_files/user-123/folder-456/subfolder/test.pdf",
        "userId": "user-123",
        "folderId": "folder-456",
        "folderName": "Test Folder",
        "fileExtension": ".pdf"
    }

    lambda_handler(event, LambdaContextMock())

    # SQSメッセージの内容を確認
    call_args = mock_sqs.send_message.call_args
    message_body = json.loads(call_args[1]["MessageBody"])

    assert message_body["groupId"] == "group-msg"
    assert message_body["taskId"] == "task-msg"
    assert message_body["userId"] == "user-123"
    assert message_body["folderId"] == "folder-456"
    assert message_body["folderName"] == "Test Folder"
    assert message_body["fileName"] == "test.pdf"
    assert message_body["text"] == "Test chunk"
    assert message_body["index"] == 0
    assert message_body["type"] == "text"


# upload_images_to_s3_and_send_sqs関数のテスト
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.sqs")
@mock.patch(f"{PATCH_PATH}.shortuuid.uuid")
@mock.patch("os.listdir")
@mock.patch("builtins.open", mock.mock_open(read_data=b"fake image data"))
def test_upload_images_to_s3_and_send_sqs(mock_listdir, mock_uuid, mock_sqs, mock_s3):
    from file_embedding.chunker.main import upload_images_to_s3_and_send_sqs

    mock_listdir.return_value = ["image1.png", "image2.png"]
    mock_uuid.side_effect = ["task-img1", "task-img2"]
    mock_s3.put_object.return_value = {}
    mock_sqs.send_message.return_value = {}

    result = upload_images_to_s3_and_send_sqs(
        user_id="user-123",
        folder_id="folder-456",
        subfolder_path="sub/",
        file_name="test.pdf",
        group_id="group-123",
        s3_object_key="test/key",
        folder_name="Test Folder",
        start_index=5
    )

    # 戻り値は開始インデックス + 画像数
    assert result == 7

    # S3アップロードが2回呼ばれたか
    assert mock_s3.put_object.call_count == 2

    # SQSメッセージが2回送信されたか
    assert mock_sqs.send_message.call_count == 2
