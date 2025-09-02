import boto3
import json
import numpy as np
import faiss
import os
import tempfile
from typing import Dict, List, Any, Optional, Tuple
from aws_lambda_powertools import Logger
from botocore.exceptions import ClientError, BotoCoreError
from datetime import datetime, timezone, timedelta

# 環境変数の取得と検証
BUCKET_NAME = os.environ.get("BUCKET")
if not BUCKET_NAME:
    raise ValueError("BUCKET environment variable is required")

# AWSクライアントの初期化
s3 = boto3.client('s3')
logger = Logger()

# 定数
JST = timezone(timedelta(hours=9))
MAX_RETRIES = 3
CHUNK_SIZE = 1000  # バッチ処理のチャンクサイズ
DEFAULT_M = 32
DEFAULT_EF_CONSTRUCTION = 64


class EmbeddingProcessingError(Exception):
    """埋め込み処理に関するカスタム例外"""
    pass


class IndexCreationError(Exception):
    """インデックス作成に関するカスタム例外"""
    pass


def validate_event_params(event: Dict[str, Any]) -> Dict[str, str]:
    """イベントパラメータの検証と正規化"""
    required_params = ["userId", "folderId", "fileName"]
    validated_params = {}

    for param in required_params:
        value = event.get(param)
        if not value or not isinstance(value, str) or not value.strip():
            raise ValueError(f"Missing or invalid required parameter: {param}")
        validated_params[param] = value.strip()

    # subfolderPathは省略可能
    subfolder_path = event.get("subfolderPath", "").strip()
    if subfolder_path and not subfolder_path.endswith('/'):
        subfolder_path += '/'
    validated_params["subfolderPath"] = subfolder_path

    return validated_params


def load_embeddings_for_target_file(embedding_prefix: str, target_file_name: str) -> List[Dict[str, Any]]:
    """指定ファイルの埋め込みベクトルを並列で効率的に読み込み"""
    all_items = []
    processed_count = 0
    error_count = 0

    try:
        paginator = s3.get_paginator('list_objects_v2')
        pages = paginator.paginate(Bucket=BUCKET_NAME, Prefix=embedding_prefix)

        # 対象オブジェクトキーを収集
        target_keys = []
        for page in pages:
            s3_object_keys = [
                obj['Key']
                for obj in page.get('Contents', [])
                if (obj['Key'].endswith('.json') and
                    target_file_name in obj['Key'] and
                    obj.get('Size', 0) > 0)  # 空ファイルを除外
            ]
            target_keys.extend(sorted(s3_object_keys))

        if not target_keys:
            logger.warning(
                f"No embedding files found for prefix: {embedding_prefix}")
            return []

        logger.info(f"Found {len(target_keys)} embedding files to process")

        # バッチ処理で読み込み
        for i in range(0, len(target_keys), CHUNK_SIZE):
            chunk_keys = target_keys[i:i + CHUNK_SIZE]
            chunk_items = process_embedding_chunk(chunk_keys, target_file_name)
            all_items.extend(chunk_items)
            processed_count += len(chunk_items)
            error_count += len(chunk_keys) - len(chunk_items)

            logger.info(
                f"Processed chunk {i//CHUNK_SIZE + 1}: {len(chunk_items)} items")

    except Exception as e:
        raise EmbeddingProcessingError(f"Failed to load embeddings: {str(e)}")

    logger.info(f"Total processed: {processed_count}, errors: {error_count}")
    return all_items


def process_embedding_chunk(s3_keys: List[str], target_file_name: str) -> List[Dict[str, Any]]:
    """埋め込みファイルのチャンクを処理"""
    chunk_items = []

    for s3_key in s3_keys:
        try:
            item = load_single_embedding(s3_key, target_file_name)
            if item:
                chunk_items.append(item)
        except Exception as e:
            logger.warning(f"Failed to process {s3_key}: {str(e)}")
            continue

    return chunk_items


def load_single_embedding(s3_key: str, target_file_name: str) -> Optional[Dict[str, Any]]:
    """単一の埋め込みファイルを読み込み"""
    for attempt in range(MAX_RETRIES):
        try:
            response = s3.get_object(Bucket=BUCKET_NAME, Key=s3_key)
            content = response['Body'].read()

            if not content:
                logger.warning(f"Empty content in {s3_key}")
                return None

            json_obj = json.loads(content)

            # ファイル名の確認
            metadata = json_obj.get('metadata', {})
            if metadata.get('fileName') != target_file_name:
                return None

            # 必須フィールドの検証
            embedding = json_obj.get('embedding')
            if not embedding or not isinstance(embedding, list):
                logger.warning(f"Invalid embedding in {s3_key}")
                return None

            text = json_obj.get('text', "")

            # NumPy配列に変換
            try:
                arr = np.array(embedding, dtype=np.float32)
                if arr.size == 0 or len(arr.shape) != 1:
                    logger.warning(f"Invalid embedding shape in {s3_key}")
                    return None
            except (ValueError, TypeError) as e:
                logger.warning(
                    f"Failed to convert embedding to numpy array in {s3_key}: {e}")
                return None

            return {
                "embedding": arr,
                "metadata": metadata,
                "text": text,
                "s3_key": s3_key
            }

        except json.JSONDecodeError as e:
            logger.warning(f"JSON decode error in {s3_key}: {e}")
            return None
        except (ClientError, BotoCoreError) as e:
            if attempt < MAX_RETRIES - 1:
                logger.warning(
                    f"S3 error on attempt {attempt + 1} for {s3_key}: {e}")
                continue
            else:
                logger.error(
                    f"Failed to load {s3_key} after {MAX_RETRIES} attempts: {e}")
                return None
        except Exception as e:
            logger.error(f"Unexpected error loading {s3_key}: {e}")
            return None

    return None


def create_faiss_index(embeddings: List[np.ndarray],
                       m: int = DEFAULT_M,
                       ef_construction: int = DEFAULT_EF_CONSTRUCTION) -> faiss.IndexHNSWFlat:
    """FAISS HNSWインデックスを作成"""
    try:
        # 埋め込みを結合してL2正規化
        xb = np.stack(embeddings).astype(np.float32)

        # ゼロベクトルをチェック
        norms = np.linalg.norm(xb, axis=1, keepdims=True)
        zero_mask = norms.flatten() == 0
        if np.any(zero_mask):
            logger.warning(
                f"Found {np.sum(zero_mask)} zero vectors, replacing with small random values")
            xb[zero_mask] = np.random.normal(
                0, 1e-6, (np.sum(zero_mask), xb.shape[1])).astype(np.float32)
            norms = np.linalg.norm(xb, axis=1, keepdims=True)

        # L2正規化
        xb = xb / norms

        dim = xb.shape[1]
        logger.info(
            f"Creating HNSW index: dim={dim}, M={m}, ef_construction={ef_construction}")

        # インデックス作成
        index = faiss.IndexHNSWFlat(dim, m, faiss.METRIC_INNER_PRODUCT)
        index.hnsw.efConstruction = ef_construction
        index.add(xb)

        logger.info(
            f"HNSW index created successfully with {index.ntotal} vectors")
        return index

    except Exception as e:
        raise IndexCreationError(f"Failed to create FAISS index: {str(e)}")


def save_index_to_s3(index: faiss.IndexHNSWFlat, s3_path: str, file_name: str) -> None:
    """FAISSインデックスをS3に保存"""
    with tempfile.NamedTemporaryFile(suffix='.index', delete=False) as temp_file:
        try:
            # 一時ファイルに保存
            faiss.write_index(index, temp_file.name)

            # S3にアップロード
            with open(temp_file.name, 'rb') as f:
                s3.upload_fileobj(
                    f,
                    BUCKET_NAME,
                    s3_path,
                    ExtraArgs={
                        'ServerSideEncryption': 'AES256',
                        'Metadata': {
                            'created_at': datetime.now(JST).isoformat(),
                            'index_type': 'HNSW',
                            'vector_count': str(index.ntotal)
                        }
                    }
                )

            logger.info(f"Index saved to S3: {s3_path}")

        except Exception as e:
            raise IndexCreationError(f"Failed to save index to S3: {str(e)}")
        finally:
            # 一時ファイルを削除
            try:
                os.unlink(temp_file.name)
            except OSError:
                pass


def save_metadata_to_s3(items: List[Dict[str, Any]], s3_path: str, file_name: str) -> None:
    """メタデータをS3に保存"""
    try:
        metadata_list = []
        for i, item in enumerate(items):
            merged_entry = {**item["metadata"], "text": item["text"]}
            metadata_list.append(merged_entry)

        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as temp_file:
            try:
                json.dump(metadata_list, temp_file,
                          ensure_ascii=False, separators=(',', ':'))
                temp_file.flush()

                # S3にアップロード
                with open(temp_file.name, 'rb') as f:
                    s3.upload_fileobj(
                        f,
                        BUCKET_NAME,
                        s3_path,
                        ExtraArgs={
                            'ServerSideEncryption': 'AES256',
                            'ContentType': 'application/json',
                            'Metadata': {
                                'created_at': datetime.now(JST).isoformat(),
                                'vector_count': str(len(metadata_list))
                            }
                        }
                    )

                logger.info(f"Metadata saved to S3: {s3_path}")

            finally:
                try:
                    os.unlink(temp_file.name)
                except OSError:
                    pass

    except Exception as e:
        raise IndexCreationError(f"Failed to save metadata to S3: {str(e)}")


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """Lambda メインハンドラー"""
    try:
        # パラメータ検証
        params = validate_event_params(event)
        user_id = params["userId"]
        folder_id = params["folderId"]
        subfolder_path = params["subfolderPath"]
        file_name = params["fileName"]

        # S3パスの構築
        embedding_prefix = f'users/{user_id}/{folder_id}/embeddings/{subfolder_path}{file_name}/'
        index_save_path = f'users/{user_id}/{folder_id}/indexes/{subfolder_path}{file_name}.index'
        meta_save_path = f'users/{user_id}/{folder_id}/indexes/{subfolder_path}{file_name}.metadata.json'

        logger.info(f"Processing embeddings for file: {file_name}")
        logger.info(f"Embedding prefix: {embedding_prefix}")

        # 埋め込みデータの読み込み
        items = load_embeddings_for_target_file(embedding_prefix, file_name)

        if not items:
            error_msg = f"No valid embeddings found for file: {file_name}"
            logger.error(error_msg)
            return {
                'statusCode': 404,
                'body': json.dumps({
                    'error': error_msg,
                    'file_name': file_name,
                    'embedding_prefix': embedding_prefix
                })
            }

        logger.info(f"Loaded {len(items)} embedding items")

        # 埋め込みベクトルの抽出
        embeddings = [item["embedding"] for item in items]

        # 次元の一貫性チェック
        dimensions = [emb.shape[0] for emb in embeddings]
        if len(set(dimensions)) > 1:
            raise ValueError(
                f"Inconsistent embedding dimensions: {set(dimensions)}")

        # FAISSインデックスの作成
        index = create_faiss_index(embeddings)

        # インデックスをS3に保存
        save_index_to_s3(index, index_save_path, file_name)

        # メタデータをS3に保存
        save_metadata_to_s3(items, meta_save_path, file_name)

        # 成功レスポンス
        result = {
            'statusCode': 200,
            'body': json.dumps({
                'message': 'HNSW index created and uploaded successfully',
                'index_path': f's3://{BUCKET_NAME}/{index_save_path}',
                'metadata_path': f's3://{BUCKET_NAME}/{meta_save_path}',
                'vector_count': len(items),
                'dimension': dimensions[0],
                'file_name': file_name
            })
        }

        logger.info(
            f"Successfully processed {len(items)} vectors for {file_name}")
        return result

    except ValueError as e:
        logger.error(f"Validation error: {str(e)}")
        return {
            'statusCode': 400,
            'body': json.dumps({'error': f'Validation error: {str(e)}'})
        }
    except (EmbeddingProcessingError, IndexCreationError) as e:
        logger.error(f"Processing error: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps({'error': f'Processing error: {str(e)}'})
        }
    except Exception as e:
        logger.error(f"Unexpected error: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps({'error': f'Unexpected error: {str(e)}'})
        }
