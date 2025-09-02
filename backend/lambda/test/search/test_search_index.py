import os
import json
import pytest
import numpy as np
from unittest import mock
from unittest.mock import patch, MagicMock, call
from botocore.exceptions import ClientError, BotoCoreError
import tempfile
from datetime import datetime, timezone, timedelta

# テスト対象のモジュールをインポート
# 実際のパスに応じて調整してください
from search.search_index.main import (
    Config, SearchTask, SearchResult, FAISSSearchService,
    parse_sqs_record, lambda_handler
)

PATCH_PATH = "search.search_index.main"


class LambdaContextMock:
    """Lambda Context のモック"""
    function_name = "test_faiss_search_function"
    memory_limit_in_mb = 512
    invoked_function_arn = "arn:aws:lambda:ap-northeast-1:123456789:function:test_faiss_search_function"
    aws_request_id = "test-request-id"


@pytest.fixture
def mock_env_vars():
    """環境変数のモック"""
    env_vars = {
        'REGION': 'ap-northeast-1',
        'BUCKET': 'test-bucket',
        'TASK_STATUS_TABLE': 'test-task-status-table',
        'SCORE_THRESHOLD': '0.1',
        'SEARCH_K': '5',
        'EF_SEARCH': '64'
    }
    with patch.dict(os.environ, env_vars):
        yield env_vars


@pytest.fixture
def sample_config():
    """テスト用の設定"""
    return Config(
        region='ap-northeast-1',
        bucket='test-bucket',
        task_status_table='test-task-status-table',
        score_threshold=0.1,
        search_k=5,
        ef_search=64,
        jst_offset=9
    )


@pytest.fixture
def sample_search_task():
    """テスト用の検索タスク"""
    return SearchTask(
        user_id='user-123',
        folder_id='folder-456',
        subfolder_path='subfolder/',
        file_name='test_document.pdf',
        query_vector=[0.1, 0.2, 0.3, 0.4, 0.5] * 200,  # 1000次元ベクトル
        group_id='group-789',
        task_id='task-abc'
    )


@pytest.fixture
def sample_task_dict():
    """テスト用のタスクデータ（辞書形式）"""
    return {
        'userId': 'user-123',
        'folderId': 'folder-456',
        'subfolderPath': 'subfolder/',
        'fileName': 'test_document.pdf',
        'queryVector': [0.1, 0.2, 0.3, 0.4, 0.5] * 200,
        'groupId': 'group-789',
        'taskId': 'task-abc'
    }


@pytest.fixture
def sample_sqs_record(sample_task_dict):
    """SQSレコードのサンプル"""
    return {
        "Records": [
            {
                "body": json.dumps(sample_task_dict)
            }
        ]
    }


@pytest.fixture
def mock_faiss_index():
    """FAISSインデックスのモック"""
    mock_index = MagicMock()
    mock_index.search.return_value = (
        np.array([[0.8, 0.7, 0.6, 0.5, 0.4]]),  # scores
        np.array([[0, 1, 2, 3, 4]])  # indices
    )
    mock_index.hnsw = MagicMock()
    return mock_index


@pytest.fixture
def mock_logger():
    """ロガーのモック"""
    return MagicMock()


# Config クラスのテスト

def test_config_from_env(mock_env_vars):
    """環境変数からのConfig作成テスト"""
    config = Config.from_env()

    assert config.bucket == 'test-bucket'
    assert config.task_status_table == 'test-task-status-table'
    assert config.score_threshold == 0.1
    assert config.search_k == 5
    assert config.ef_search == 64
    assert config.jst_offset == 9


def test_config_from_env_with_defaults():
    """デフォルト値でのConfig作成テスト"""
    with patch.dict(os.environ, {}, clear=True):
        config = Config.from_env()

        assert config.bucket == ''
        assert config.task_status_table == ''
        assert config.score_threshold == 0.1
        assert config.search_k == 5
        assert config.ef_search == 64


# SearchTask クラスのテスト

def test_search_task_from_dict(sample_task_dict):
    """辞書からのSearchTask作成テスト"""
    task = SearchTask.from_dict(sample_task_dict)

    assert task.user_id == 'user-123'
    assert task.folder_id == 'folder-456'
    assert task.subfolder_path == 'subfolder/'
    assert task.file_name == 'test_document.pdf'
    assert len(task.query_vector) == 1000
    assert task.group_id == 'group-789'
    assert task.task_id == 'task-abc'


def test_search_task_from_dict_missing_fields():
    """必須フィールド不足時のエラーテスト"""
    incomplete_data = {
        'userId': 'user-123',
        'folderId': 'folder-456'
        # 他の必須フィールドが不足
    }

    with pytest.raises(ValueError) as exc_info:
        SearchTask.from_dict(incomplete_data)

    assert "Missing required fields" in str(exc_info.value)


# FAISSSearchService クラスのテスト

def test_faiss_search_service_init(sample_config, mock_logger):
    """FAISSSearchService初期化テスト"""
    service = FAISSSearchService(sample_config, mock_logger)

    assert service.config == sample_config
    assert service.logger == mock_logger


@mock.patch(f"{PATCH_PATH}.boto3")
@mock.patch(f"{PATCH_PATH}.faiss")
def test_download_and_load_index_success(mock_faiss, mock_boto3, sample_config, mock_logger, mock_faiss_index):
    """インデックスダウンロードと読み込み成功テスト"""
    # S3クライアントのモック
    mock_s3 = MagicMock()
    mock_boto3.client.return_value = mock_s3

    # FAISSのモック
    mock_faiss.read_index.return_value = mock_faiss_index

    service = FAISSSearchService(sample_config, mock_logger)
    service.s3 = mock_s3

    result = service.download_and_load_index(
        'test/path/index.faiss', '/tmp/test.index')

    # S3ダウンロードが呼ばれたことを確認
    mock_s3.download_file.assert_called_once_with(
        'test-bucket', 'test/path/index.faiss', '/tmp/test.index'
    )

    # FAISSインデックス読み込みが呼ばれたことを確認
    mock_faiss.read_index.assert_called_once_with('/tmp/test.index')

    # efSearchが設定されたことを確認
    assert mock_faiss_index.hnsw.efSearch == 64

    assert result == mock_faiss_index


@mock.patch(f"{PATCH_PATH}.boto3")
def test_download_and_load_index_no_such_key(mock_boto3, sample_config, mock_logger):
    """インデックスファイルが見つからない場合のテスト"""
    # S3クライアントのモック
    mock_s3 = MagicMock()
    mock_s3.download_file.side_effect = ClientError(
        {'Error': {'Code': 'NoSuchKey'}}, 'download_file'
    )
    mock_boto3.client.return_value = mock_s3

    service = FAISSSearchService(sample_config, mock_logger)
    service.s3 = mock_s3

    with pytest.raises(FileNotFoundError):
        service.download_and_load_index(
            'test/path/index.faiss', '/tmp/test.index')


def test_normalize_vector(sample_config, mock_logger):
    """ベクトル正規化テスト"""
    service = FAISSSearchService(sample_config, mock_logger)

    # 正常なベクトル
    vector = np.array([3.0, 4.0])
    normalized = service.normalize_vector(vector)
    expected = np.array([0.6, 0.8])
    np.testing.assert_array_almost_equal(normalized, expected)

    # ゼロベクトル
    zero_vector = np.array([0.0, 0.0])
    normalized_zero = service.normalize_vector(zero_vector)
    np.testing.assert_array_equal(normalized_zero, zero_vector)


def test_search_similar_vectors(sample_config, mock_logger, mock_faiss_index):
    """類似ベクトル検索テスト"""
    service = FAISSSearchService(sample_config, mock_logger)

    query_vector = np.array([0.1, 0.2, 0.3, 0.4, 0.5])
    results = service.search_similar_vectors(mock_faiss_index, query_vector)

    # 検索が実行されたことを確認
    mock_faiss_index.search.assert_called_once()

    # 結果の確認（閾値0.1以上のもの）
    assert len(results) == 5
    assert all(isinstance(r, SearchResult) for r in results)
    assert all(r.score >= 0.1 for r in results)
    assert results[0].score == 0.8
    assert results[0].index == 0


@mock.patch(f"{PATCH_PATH}.boto3")
def test_update_task_status_success(mock_boto3, sample_config, mock_logger, sample_search_task):
    """タスクステータス更新成功テスト"""
    # DynamoDBクライアントのモック
    mock_ddb = MagicMock()
    mock_boto3.client.return_value = mock_ddb

    service = FAISSSearchService(sample_config, mock_logger)
    service.ddb = mock_ddb

    results = [
        SearchResult(index=0, score=0.8),
        SearchResult(index=1, score=0.7)
    ]

    service.update_task_status(sample_search_task, 'DONE', results)

    # DynamoDBにputが呼ばれたことを確認
    mock_ddb.put_item.assert_called_once()

    # 呼び出し引数の確認
    call_args = mock_ddb.put_item.call_args
    assert call_args[1]['TableName'] == 'test-task-status-table'

    item = call_args[1]['Item']
    assert item['PK']['S'] == 'SEARCH#group-789'
    assert item['SK']['S'] == 'task-abc'
    assert item['status']['S'] == 'DONE'
    assert item['fileName']['S'] == 'test_document.pdf'
    assert len(item['results']['L']) == 2


@mock.patch(f"{PATCH_PATH}.os")
def test_process_search_task_success(mock_os, sample_config, mock_logger, sample_search_task, mock_faiss_index):
    """検索タスク処理成功テスト"""
    service = FAISSSearchService(sample_config, mock_logger)

    # モックの設定
    service.download_and_load_index = MagicMock(return_value=mock_faiss_index)
    service.search_similar_vectors = MagicMock(return_value=[
        SearchResult(index=0, score=0.8)
    ])
    service.update_task_status = MagicMock()

    service.process_search_task(sample_search_task)

    # 各メソッドが呼ばれたことを確認
    expected_s3_key = 'users/user-123/folder-456/indexes/subfolder/test_document.pdf.index'
    service.download_and_load_index.assert_called_once()
    service.search_similar_vectors.assert_called_once_with(
        mock_faiss_index, sample_search_task.query_vector)
    service.update_task_status.assert_called_once()

    # 一時ファイルの削除が呼ばれたことを確認
    mock_os.remove.assert_called_once()


def test_process_search_task_error(sample_config, mock_logger, sample_search_task):
    """検索タスク処理エラーテスト"""
    service = FAISSSearchService(sample_config, mock_logger)

    # エラーを発生させる
    service.download_and_load_index = MagicMock(
        side_effect=Exception("Test error"))
    service.update_task_status = MagicMock()

    with pytest.raises(Exception):
        service.process_search_task(sample_search_task)

    # エラー時のステータス更新が呼ばれたことを確認
    service.update_task_status.assert_called_once_with(
        sample_search_task, "FAILED", [])


# parse_sqs_record のテスト

def test_parse_sqs_record_success(mock_logger, sample_task_dict):
    """SQSレコード解析成功テスト"""
    record = {"body": json.dumps(sample_task_dict)}

    task = parse_sqs_record(record, mock_logger)

    assert task is not None
    assert task.user_id == 'user-123'
    assert task.task_id == 'task-abc'


def test_parse_sqs_record_invalid_json(mock_logger):
    """無効なJSON形式のテスト"""
    record = {"body": "invalid json"}

    task = parse_sqs_record(record, mock_logger)

    assert task is None
    mock_logger.error.assert_called_once()


def test_parse_sqs_record_missing_fields(mock_logger):
    """必須フィールド不足のテスト"""
    incomplete_data = {"userId": "user-123"}
    record = {"body": json.dumps(incomplete_data)}

    task = parse_sqs_record(record, mock_logger)

    assert task is None
    mock_logger.error.assert_called_once()


# lambda_handler のテスト

@mock.patch(f"{PATCH_PATH}.search_service")
def test_lambda_handler_success(mock_search_service, sample_sqs_record):
    """Lambda handler 成功テスト"""
    # モックの設定
    mock_search_service.process_search_task = MagicMock()

    response = lambda_handler(sample_sqs_record, LambdaContextMock())

    # 正常終了の確認
    assert response["statusCode"] == 200

    body = json.loads(response["body"])
    assert body["message"] == "Search Index processing completed"
    assert body["processed"] == 1
    assert body["errors"] == 0

    # 処理が呼ばれたことを確認
    mock_search_service.process_search_task.assert_called_once()


@mock.patch(f"{PATCH_PATH}.search_service")
def test_lambda_handler_processing_error(mock_search_service, sample_sqs_record):
    """Lambda handler 処理エラーテスト"""
    # 処理エラーを発生させる
    mock_search_service.process_search_task.side_effect = Exception(
        "Processing error")

    response = lambda_handler(sample_sqs_record, LambdaContextMock())

    # 正常終了だが、エラーカウントが上がることを確認
    assert response["statusCode"] == 200

    body = json.loads(response["body"])
    assert body["processed"] == 0
    assert body["errors"] == 1


def test_lambda_handler_empty_records():
    """空のレコードのテスト"""
    event = {"Records": []}

    response = lambda_handler(event, LambdaContextMock())

    assert response["statusCode"] == 200
    body = json.loads(response["body"])
    assert body["processed"] == 0
    assert body["errors"] == 0


@mock.patch(f"{PATCH_PATH}.search_service")
def test_lambda_handler_critical_error(mock_search_service):
    """Lambda handler 重大エラーテスト"""
    # 重大なエラーを発生させる
    mock_search_service.process_search_task.side_effect = Exception(
        "Critical error")

    # 不正なイベント形式でエラーを発生
    invalid_event = None

    response = lambda_handler(invalid_event, LambdaContextMock())

    assert response["statusCode"] == 500
    body = json.loads(response["body"])
    assert body["message"] == "Internal server error"


# 統合テスト

@mock.patch(f"{PATCH_PATH}.boto3")
@mock.patch(f"{PATCH_PATH}.faiss")
@mock.patch(f"{PATCH_PATH}.os")
def test_integration_full_processing(mock_os, mock_faiss, mock_boto3, mock_env_vars, sample_sqs_record, mock_faiss_index):
    """フル処理の統合テスト"""
    # S3とDynamoDBクライアントのモック
    mock_s3 = MagicMock()
    mock_ddb = MagicMock()
    mock_boto3.client.side_effect = lambda service: mock_s3 if service == 's3' else mock_ddb

    # FAISSのモック
    mock_faiss.read_index.return_value = mock_faiss_index

    # グローバル変数の再初期化をモック
    with patch(f"{PATCH_PATH}.search_service") as mock_service:
        mock_service.process_search_task = MagicMock()

        response = lambda_handler(sample_sqs_record, LambdaContextMock())

        assert response["statusCode"] == 200
        mock_service.process_search_task.assert_called_once()


# エッジケーステスト

def test_search_result_dataclass():
    """SearchResult データクラスのテスト"""
    result = SearchResult(index=5, score=0.75)

    assert result.index == 5
    assert result.score == 0.75


def test_search_similar_vectors_with_invalid_indices(sample_config, mock_logger):
    """無効なインデックスを含む検索結果のテスト"""
    service = FAISSSearchService(sample_config, mock_logger)

    # 無効なインデックス(-1)を含むモック
    mock_index = MagicMock()
    mock_index.search.return_value = (
        np.array([[0.8, 0.7, 0.6, 0.5, 0.4]]),  # scores
        np.array([[-1, 1, -1, 3, 4]])  # indices with invalid -1
    )

    query_vector = np.array([0.1, 0.2, 0.3, 0.4, 0.5])
    results = service.search_similar_vectors(mock_index, query_vector)

    # 無効なインデックス(-1)が除外されることを確認
    assert len(results) == 3  # -1が2個除外される
    assert all(r.index != -1 for r in results)


def test_search_similar_vectors_below_threshold(sample_config, mock_logger):
    """閾値以下のスコアを含む検索結果のテスト"""
    # 閾値を0.5に設定
    config = Config(
        region='ap-northeast-1',
        bucket='test-bucket',
        task_status_table='test-task-status-table',
        score_threshold=0.5,  # 閾値を高く設定
        search_k=5,
        ef_search=64,
        jst_offset=9
    )

    service = FAISSSearchService(config, mock_logger)

    mock_index = MagicMock()
    mock_index.search.return_value = (
        np.array([[0.8, 0.7, 0.3, 0.2, 0.1]]),  # 一部が閾値以下
        np.array([[0, 1, 2, 3, 4]])
    )

    query_vector = np.array([0.1, 0.2, 0.3, 0.4, 0.5])
    results = service.search_similar_vectors(mock_index, query_vector)

    # 閾値以上のもののみが返されることを確認
    assert len(results) == 2  # 0.8と0.7のみ
    assert all(r.score >= 0.5 for r in results)
