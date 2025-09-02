import os
import json
import pytest
import numpy as np
import tempfile
from unittest import mock
from unittest.mock import MagicMock, patch, call, mock_open
from botocore.exceptions import ClientError, BotoCoreError
from datetime import datetime, timezone, timedelta
import faiss
from file_embedding.create_index.main import (
    lambda_handler,
    validate_event_params,
    load_embeddings_for_target_file,
    process_embedding_chunk,
    load_single_embedding,
    create_faiss_index,
    save_index_to_s3,
    save_metadata_to_s3,
    EmbeddingProcessingError,
    IndexCreationError
)


class LambdaContextMock:
    function_name = "test_function"
    memory_limit_in_mb = 512
    invoked_function_arn = "arn:aws:lambda:region:account-id:function:test_function"
    aws_request_id = "test-request-id"


@pytest.fixture(autouse=True)
def set_env(monkeypatch):
    monkeypatch.setenv("BUCKET", "test-bucket")


@pytest.fixture
def sample_embedding_data():
    """サンプル埋め込みデータ"""
    return {
        "embedding": [0.1, 0.2, 0.3, 0.4, 0.5],
        "text": "Sample text content",
        "metadata": {
            "fileName": "test.pdf",
            "index": 0,
            "userId": "user-123",
            "folderId": "folder-456"
        }
    }


@pytest.fixture
def sample_embedding_items():
    """複数の埋め込みアイテム"""
    return [
        {
            "embedding": np.array([0.1, 0.2, 0.3, 0.4, 0.5], dtype=np.float32),
            "text": "First text chunk",
            "metadata": {"fileName": "test.pdf", "index": 0},
            "s3_key": "path/to/embedding1.json"
        },
        {
            "embedding": np.array([0.2, 0.3, 0.4, 0.5, 0.6], dtype=np.float32),
            "text": "Second text chunk",
            "metadata": {"fileName": "test.pdf", "index": 1},
            "s3_key": "path/to/embedding2.json"
        },
        {
            "embedding": np.array([0.3, 0.4, 0.5, 0.6, 0.7], dtype=np.float32),
            "text": "Third text chunk",
            "metadata": {"fileName": "test.pdf", "index": 2},
            "s3_key": "path/to/embedding3.json"
        }
    ]


PATCH_PATH = "file_embedding.create_index.main"


# validate_event_params のテスト
def test_validate_event_params_success():
    """正常なイベントパラメータの検証"""
    event = {
        "userId": "user-123",
        "folderId": "folder-456",
        "fileName": "test.pdf",
        "subfolderPath": "documents/"
    }

    result = validate_event_params(event)

    assert result["userId"] == "user-123"
    assert result["folderId"] == "folder-456"
    assert result["fileName"] == "test.pdf"
    assert result["subfolderPath"] == "documents/"


def test_validate_event_params_missing_subfolder():
    """subfolderPathが省略された場合"""
    event = {
        "userId": "user-123",
        "folderId": "folder-456",
        "fileName": "test.pdf"
    }

    result = validate_event_params(event)
    assert result["subfolderPath"] == ""


def test_validate_event_params_subfolder_without_slash():
    """subfolderPathに末尾のスラッシュがない場合"""
    event = {
        "userId": "user-123",
        "folderId": "folder-456",
        "fileName": "test.pdf",
        "subfolderPath": "documents"
    }

    result = validate_event_params(event)
    assert result["subfolderPath"] == "documents/"


def test_validate_event_params_missing_required():
    """必須パラメータが不足している場合"""
    event = {
        "userId": "user-123",
        "folderId": "folder-456"
        # fileName が不足
    }

    with pytest.raises(ValueError, match="Missing or invalid required parameter: fileName"):
        validate_event_params(event)


def test_validate_event_params_empty_values():
    """空の値が渡された場合"""
    event = {
        "userId": "",
        "folderId": "folder-456",
        "fileName": "test.pdf"
    }

    with pytest.raises(ValueError, match="Missing or invalid required parameter: userId"):
        validate_event_params(event)


# load_single_embedding のテスト
@mock.patch(f"{PATCH_PATH}.s3")
def test_load_single_embedding_success(mock_s3, sample_embedding_data):
    """単一埋め込みファイルの正常読み込み"""
    mock_response = {
        'Body': MagicMock()
    }
    mock_response['Body'].read.return_value = json.dumps(
        sample_embedding_data).encode()
    mock_s3.get_object.return_value = mock_response

    result = load_single_embedding("test/path.json", "test.pdf")

    assert result is not None
    assert np.array_equal(result["embedding"], np.array(
        [0.1, 0.2, 0.3, 0.4, 0.5], dtype=np.float32))
    assert result["text"] == "Sample text content"
    assert result["metadata"]["fileName"] == "test.pdf"


@mock.patch(f"{PATCH_PATH}.s3")
def test_load_single_embedding_wrong_filename(mock_s3, sample_embedding_data):
    """異なるファイル名の埋め込みを除外"""
    sample_embedding_data["metadata"]["fileName"] = "different.pdf"
    mock_response = {
        'Body': MagicMock()
    }
    mock_response['Body'].read.return_value = json.dumps(
        sample_embedding_data).encode()
    mock_s3.get_object.return_value = mock_response

    result = load_single_embedding("test/path.json", "test.pdf")

    assert result is None


@mock.patch(f"{PATCH_PATH}.s3")
def test_load_single_embedding_invalid_json(mock_s3):
    """無効なJSONの場合"""
    mock_response = {
        'Body': MagicMock()
    }
    mock_response['Body'].read.return_value = b"invalid json"
    mock_s3.get_object.return_value = mock_response

    result = load_single_embedding("test/path.json", "test.pdf")

    assert result is None


@mock.patch(f"{PATCH_PATH}.s3")
def test_load_single_embedding_s3_error_with_retry(mock_s3):
    """S3エラーでリトライ後成功"""
    sample_data = {
        "embedding": [0.1, 0.2, 0.3],
        "text": "test",
        "metadata": {"fileName": "test.pdf"}
    }

    mock_body = MagicMock()
    mock_body.read.return_value = json.dumps(sample_data).encode()

    mock_s3.get_object.side_effect = [
        ClientError({'Error': {'Code': 'ThrottlingException'}}, 'GetObject'),
        ClientError({'Error': {'Code': 'ThrottlingException'}}, 'GetObject'),
        {'Body': mock_body}
    ]

    result = load_single_embedding("test/path.json", "test.pdf")

    assert result is not None
    assert mock_s3.get_object.call_count == 3
    assert np.allclose(result['embedding'], np.array(
        [0.1, 0.2, 0.3], dtype=np.float32))
    assert result['metadata']['fileName'] == "test.pdf"
    assert result['text'] == "test"


@mock.patch(f"{PATCH_PATH}.s3")
def test_load_single_embedding_empty_content(mock_s3):
    """空のコンテンツの場合"""
    mock_response = {
        'Body': MagicMock()
    }
    mock_response['Body'].read.return_value = b""
    mock_s3.get_object.return_value = mock_response

    result = load_single_embedding("test/path.json", "test.pdf")

    assert result is None


# process_embedding_chunk のテスト
@mock.patch(f"{PATCH_PATH}.load_single_embedding")
def test_process_embedding_chunk_success(mock_load_single):
    """埋め込みチャンクの正常処理"""
    mock_load_single.side_effect = [
        {"embedding": np.array([1, 2, 3]), "text": "text1", "metadata": {}},
        {"embedding": np.array([4, 5, 6]), "text": "text2", "metadata": {}},
        None  # 3番目は失敗
    ]

    s3_keys = ["key1.json", "key2.json", "key3.json"]
    result = process_embedding_chunk(s3_keys, "test.pdf")

    assert len(result) == 2
    assert mock_load_single.call_count == 3


@mock.patch(f"{PATCH_PATH}.load_single_embedding")
def test_process_embedding_chunk_with_errors(mock_load_single):
    """一部のファイル処理でエラーが発生"""
    mock_load_single.side_effect = [
        {"embedding": np.array([1, 2, 3]), "text": "text1", "metadata": {}},
        Exception("Processing error"),
        {"embedding": np.array([4, 5, 6]), "text": "text2", "metadata": {}}
    ]

    s3_keys = ["key1.json", "key2.json", "key3.json"]
    result = process_embedding_chunk(s3_keys, "test.pdf")

    assert len(result) == 2  # エラーのあるファイルは除外される


# load_embeddings_for_target_file のテスト
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.process_embedding_chunk")
def test_load_embeddings_for_target_file_success(mock_process_chunk, mock_s3):
    """対象ファイルの埋め込み読み込み成功"""
    # S3リストのモック
    mock_paginator = MagicMock()
    mock_s3.get_paginator.return_value = mock_paginator
    mock_paginator.paginate.return_value = [
        {
            'Contents': [
                {'Key': 'users/123/456/embeddings/test.pdf/chunk_0.json', 'Size': 100},
                {'Key': 'users/123/456/embeddings/test.pdf/chunk_1.json', 'Size': 150},
                {'Key': 'users/123/456/embeddings/other.pdf/chunk_0.json',
                    'Size': 200}  # 除外される
            ]
        }
    ]

    # チャンク処理のモック
    mock_process_chunk.return_value = [
        {"embedding": np.array([1, 2, 3]), "text": "text1"},
        {"embedding": np.array([4, 5, 6]), "text": "text2"}
    ]

    result = load_embeddings_for_target_file(
        "users/123/456/embeddings/", "test.pdf")

    assert len(result) == 2
    mock_process_chunk.assert_called_once()


@mock.patch(f"{PATCH_PATH}.s3")
def test_load_embeddings_for_target_file_no_files(mock_s3):
    """対象ファイルが見つからない場合"""
    mock_paginator = MagicMock()
    mock_s3.get_paginator.return_value = mock_paginator
    mock_paginator.paginate.return_value = [{'Contents': []}]

    result = load_embeddings_for_target_file(
        "users/123/456/embeddings/", "test.pdf")

    assert result == []


@mock.patch(f"{PATCH_PATH}.s3")
def test_load_embeddings_for_target_file_s3_error(mock_s3):
    """S3エラーの場合"""
    mock_s3.get_paginator.side_effect = ClientError(
        {'Error': {'Code': 'AccessDenied'}}, 'ListObjectsV2'
    )

    with pytest.raises(EmbeddingProcessingError):
        load_embeddings_for_target_file(
            "users/123/456/embeddings/", "test.pdf")


# create_faiss_index のテスト
def test_create_faiss_index_success():
    """FAISSインデックス作成成功"""
    embeddings = [
        np.array([0.1, 0.2, 0.3, 0.4, 0.5], dtype=np.float32),
        np.array([0.2, 0.3, 0.4, 0.5, 0.6], dtype=np.float32),
        np.array([0.3, 0.4, 0.5, 0.6, 0.7], dtype=np.float32)
    ]

    index = create_faiss_index(embeddings)

    assert isinstance(index, faiss.IndexHNSWFlat)
    assert index.ntotal == 3
    assert index.d == 5


def test_create_faiss_index_with_zero_vectors():
    """ゼロベクトルを含む場合"""
    embeddings = [
        np.array([0.1, 0.2, 0.3, 0.4, 0.5], dtype=np.float32),
        np.array([0.0, 0.0, 0.0, 0.0, 0.0], dtype=np.float32),  # ゼロベクトル
        np.array([0.3, 0.4, 0.5, 0.6, 0.7], dtype=np.float32)
    ]

    index = create_faiss_index(embeddings)

    assert isinstance(index, faiss.IndexHNSWFlat)
    assert index.ntotal == 3


def test_create_faiss_index_empty_embeddings():
    """空の埋め込みリストの場合"""
    embeddings = []

    with pytest.raises(IndexCreationError):
        create_faiss_index(embeddings)


# save_index_to_s3 のテスト
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.faiss.write_index")
@mock.patch("tempfile.NamedTemporaryFile")
@mock.patch("builtins.open", mock_open(read_data=b"fake index data"))
@mock.patch("os.unlink")
def test_save_index_to_s3_success(mock_unlink, mock_temp_file, mock_write_index, mock_s3):
    """インデックスのS3保存成功"""
    # モックの設定
    mock_temp_file.return_value.__enter__.return_value.name = "/tmp/test.index"
    mock_s3.upload_fileobj.return_value = None

    # テスト用のダミーインデックス
    dummy_index = MagicMock()
    dummy_index.ntotal = 100

    save_index_to_s3(dummy_index, "test/path.index", "test.pdf")

    mock_write_index.assert_called_once()
    mock_s3.upload_fileobj.assert_called_once()

    # アップロード時の引数を確認
    call_args = mock_s3.upload_fileobj.call_args
    extra_args = call_args[1]['ExtraArgs']
    assert extra_args['ServerSideEncryption'] == 'AES256'
    assert 'created_at' in extra_args['Metadata']


@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.faiss.write_index")
@mock.patch("tempfile.NamedTemporaryFile")
def test_save_index_to_s3_upload_error(mock_temp_file, mock_write_index, mock_s3):
    """S3アップロードエラー"""
    mock_temp_file.return_value.__enter__.return_value.name = "/tmp/test.index"
    mock_s3.upload_fileobj.side_effect = ClientError(
        {'Error': {'Code': 'AccessDenied'}}, 'PutObject'
    )

    dummy_index = MagicMock()
    dummy_index.ntotal = 100

    with pytest.raises(IndexCreationError):
        save_index_to_s3(dummy_index, "test/path.index", "test.pdf")


# save_metadata_to_s3 のテスト
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch("tempfile.NamedTemporaryFile")
@mock.patch("builtins.open", mock_open())
@mock.patch("os.unlink")
def test_save_metadata_to_s3_success(mock_unlink, mock_temp_file, mock_s3, sample_embedding_items):
    """メタデータのS3保存成功"""
    mock_temp_file.return_value.__enter__.return_value.name = "/tmp/test.json"
    mock_s3.upload_fileobj.return_value = None

    save_metadata_to_s3(sample_embedding_items, "test/path.json", "test.pdf")

    mock_s3.upload_fileobj.assert_called_once()

    # アップロード時の引数を確認
    call_args = mock_s3.upload_fileobj.call_args
    extra_args = call_args[1]['ExtraArgs']
    assert extra_args['ContentType'] == 'application/json'
    assert extra_args['ServerSideEncryption'] == 'AES256'


# lambda_handler のテスト - 正常系
@mock.patch(f"{PATCH_PATH}.save_metadata_to_s3")
@mock.patch(f"{PATCH_PATH}.save_index_to_s3")
@mock.patch(f"{PATCH_PATH}.create_faiss_index")
@mock.patch(f"{PATCH_PATH}.load_embeddings_for_target_file")
def test_lambda_handler_success(mock_load_embeddings, mock_create_index,
                                mock_save_index, mock_save_metadata, sample_embedding_items):
    """Lambda正常処理"""
    # モックの設定
    mock_load_embeddings.return_value = sample_embedding_items
    mock_index = MagicMock()
    mock_index.ntotal = 3
    mock_create_index.return_value = mock_index

    event = {
        "userId": "user-123",
        "folderId": "folder-456",
        "fileName": "test.pdf",
        "subfolderPath": "documents/"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 200
    body = json.loads(response["body"])
    assert body["message"] == "HNSW index created and uploaded successfully"
    assert body["vector_count"] == 3
    assert body["dimension"] == 5
    assert body["file_name"] == "test.pdf"

    # 各関数が呼び出されたか確認
    mock_load_embeddings.assert_called_once()
    mock_create_index.assert_called_once()
    mock_save_index.assert_called_once()
    mock_save_metadata.assert_called_once()


# lambda_handler のテスト - 異常系
def test_lambda_handler_validation_error():
    """バリデーションエラー"""
    event = {
        "userId": "user-123",
        "folderId": "folder-456"
        # fileName が不足
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 400
    body = json.loads(response["body"])
    assert "Validation error" in body["error"]


@mock.patch(f"{PATCH_PATH}.load_embeddings_for_target_file")
def test_lambda_handler_no_embeddings(mock_load_embeddings):
    """埋め込みが見つからない場合"""
    mock_load_embeddings.return_value = []

    event = {
        "userId": "user-123",
        "folderId": "folder-456",
        "fileName": "test.pdf"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 404
    body = json.loads(response["body"])
    assert "No valid embeddings found" in body["error"]


@mock.patch(f"{PATCH_PATH}.load_embeddings_for_target_file")
def test_lambda_handler_inconsistent_dimensions(mock_load_embeddings):
    """次元が一致しない埋め込み"""
    inconsistent_items = [
        {
            "embedding": np.array([0.1, 0.2, 0.3], dtype=np.float32),  # 3次元
            "text": "text1",
            "metadata": {},
            "s3_key": "key1"
        },
        {
            # 5次元
            "embedding": np.array([0.1, 0.2, 0.3, 0.4, 0.5], dtype=np.float32),
            "text": "text2",
            "metadata": {},
            "s3_key": "key2"
        }
    ]
    mock_load_embeddings.return_value = inconsistent_items

    event = {
        "userId": "user-123",
        "folderId": "folder-456",
        "fileName": "test.pdf"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 400
    body = json.loads(response["body"])
    assert "Inconsistent embedding dimensions" in body["error"]


@mock.patch(f"{PATCH_PATH}.load_embeddings_for_target_file")
def test_lambda_handler_embedding_processing_error(mock_load_embeddings):
    """埋め込み処理エラー"""
    mock_load_embeddings.side_effect = EmbeddingProcessingError(
        "Processing failed")

    event = {
        "userId": "user-123",
        "folderId": "folder-456",
        "fileName": "test.pdf"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 500
    body = json.loads(response["body"])
    assert "Processing error" in body["error"]


@mock.patch(f"{PATCH_PATH}.create_faiss_index")
@mock.patch(f"{PATCH_PATH}.load_embeddings_for_target_file")
def test_lambda_handler_index_creation_error(mock_load_embeddings, mock_create_index, sample_embedding_items):
    """インデックス作成エラー"""
    mock_load_embeddings.return_value = sample_embedding_items
    mock_create_index.side_effect = IndexCreationError("Index creation failed")

    event = {
        "userId": "user-123",
        "folderId": "folder-456",
        "fileName": "test.pdf"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 500
    body = json.loads(response["body"])
    assert "Processing error" in body["error"]


@mock.patch(f"{PATCH_PATH}.load_embeddings_for_target_file")
def test_lambda_handler_unexpected_error(mock_load_embeddings):
    """予期しないエラー"""
    mock_load_embeddings.side_effect = Exception("Unexpected error")

    event = {
        "userId": "user-123",
        "folderId": "folder-456",
        "fileName": "test.pdf"
    }

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 500
    body = json.loads(response["body"])
    assert "Unexpected error" in body["error"]


# エッジケースのテスト
def test_lambda_handler_subfolder_path_normalization():
    """subfolderPathの正規化テスト"""
    event = {
        "userId": "user-123",
        "folderId": "folder-456",
        "fileName": "test.pdf",
        "subfolderPath": "  documents  "  # 前後に空白
    }

    with mock.patch(f"{PATCH_PATH}.load_embeddings_for_target_file") as mock_load:
        mock_load.return_value = []
        lambda_handler(event, LambdaContextMock())

        # 呼び出し時のパスを確認
        call_args = mock_load.call_args[0]
        assert "documents/" in call_args[0]  # 末尾にスラッシュが追加されている


# 大量データのテスト
@mock.patch(f"{PATCH_PATH}.s3")
@mock.patch(f"{PATCH_PATH}.process_embedding_chunk")
def test_load_embeddings_large_dataset(mock_process_chunk, mock_s3):
    """大量の埋め込みファイルの処理"""
    # 大量のファイル（2000個）をシミュレート
    large_contents = []
    for i in range(2000):
        large_contents.append({
            'Key': f'users/123/456/embeddings/test.pdf/chunk_{i}.json',
            'Size': 100
        })

    mock_paginator = MagicMock()
    mock_s3.get_paginator.return_value = mock_paginator
    mock_paginator.paginate.return_value = [{'Contents': large_contents}]

    # 各チャンクで1つのアイテムを返す
    mock_process_chunk.return_value = [
        {"embedding": np.array([1, 2, 3]), "text": "text"}]

    result = load_embeddings_for_target_file(
        "users/123/456/embeddings/", "test.pdf")

    # チャンク処理が複数回呼ばれることを確認（CHUNK_SIZE=1000なので2回）
    assert mock_process_chunk.call_count == 2
    assert len(result) == 2  # 各チャンクから1つずつ
