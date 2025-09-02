import os
import json
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from aws_lambda_powertools import Logger
import shortuuid
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional

# 環境変数の取得と検証
BUCKET = os.environ.get("BUCKET")
REGION = os.environ.get("REGION")
USER_CONTENT_TABLE = os.environ.get("USER_CONTENT_TABLE")
MAX_FILE_SIZE = os.environ.get("MAX_FILE_SIZE")
TIMEOUT_LAMBDA = os.environ.get("TIMEOUT_LAMBDA")
TIMEOUT_LAMBDA_INVOKE_ROLE = os.environ.get("TIMEOUT_LAMBDA_INVOKE_ROLE")

if not BUCKET or not REGION or not USER_CONTENT_TABLE or not MAX_FILE_SIZE:
    raise ValueError(
        "BUCKET and REGION and USER_CONTENT_TABLE and MAX_FILE_SIZE environment variables are required")
MAX_FILE_SIZE = int(MAX_FILE_SIZE)

logger = Logger()

CONTENT_TYPE_MAP = {
    ".md": "application/octet-stream",
    ".txt": "text/plain",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

# S3クライアントの初期化
try:
    s3 = boto3.client(
        "s3",
        endpoint_url=f"https://s3.{REGION}.amazonaws.com",
        config=Config(
            s3={"addressing_style": "virtual"},
            region_name=REGION,
            signature_version="s3v4",
            retries={'max_attempts': 3, 'mode': 'adaptive'}
        ),
    )
except Exception as e:
    logger.error(f"Failed to initialize S3 client: {str(e)}")
    raise

try:
    ddb = boto3.resource("dynamodb", region_name=REGION)
    user_content_table = ddb.Table(USER_CONTENT_TABLE)
except Exception as e:
    logger.error(f"Failed to initialize DynamoDB resource: {str(e)}")
    raise

try:
    scheduler = boto3.client('scheduler', region_name=REGION)
except Exception as e:
    logger.error(f"Failed to initialize Scheduler client: {str(e)}")
    raise


def validate_file_name(file_name: str) -> bool:
    """ファイル名の妥当性を検証"""
    if not file_name:
        return False

    # 危険な文字をチェック
    dangerous_chars = ['..', '<', '>', ':', '"', '|', '?', '*']
    if any(char in file_name for char in dangerous_chars):
        return False

    # ファイル名の長さをチェック
    if len(file_name) > 255:
        return False

    return True


def get_file_extension(file_name: str) -> str:
    """ファイル拡張子を安全に取得"""
    if not file_name or "." not in file_name:
        return ""
    return "." + file_name.rsplit(".", 1)[1].lower()


def s3_folder_exists(bucket: str, prefix: str) -> bool:
    """S3フォルダの存在確認（エラーハンドリング付き）"""
    try:
        response = s3.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=1)
        return 'Contents' in response
    except ClientError as e:
        logger.error(f"Error checking folder existence: {str(e)}")
        return False


def generate_unique_folder_name(user_id: str, base_folder_name: str) -> str:
    """一意のフォルダ名を生成"""
    s3_folder_object_key = f"users/{user_id}/{base_folder_name}/"

    if not s3_folder_exists(BUCKET, s3_folder_object_key):
        return base_folder_name

    # 重複がある場合は短いUUIDを追加
    max_attempts = 10
    for _ in range(max_attempts):
        suffix = shortuuid.ShortUUID().random(length=4)
        candidate_name = f"{base_folder_name}-{suffix}"
        candidate_key = f"users/{user_id}/{candidate_name}/"

        if not s3_folder_exists(BUCKET, candidate_key):
            return candidate_name

    # 最大試行回数に達した場合はタイムスタンプを使用
    import time
    timestamp = int(time.time())
    return f"{base_folder_name}-{timestamp}"


def process_file_path(upload_file_path: str, folder_name: str) -> Dict[str, str]:
    """ファイルパスを解析して必要な情報を抽出"""
    if not upload_file_path or folder_name not in upload_file_path:
        raise ValueError(f"Invalid file path: {upload_file_path}")

    file_name = upload_file_path.split("/")[-1]

    if not validate_file_name(file_name):
        raise ValueError(f"Invalid file name: {file_name}")

    # サブフォルダパスの抽出
    try:
        subfolder_path = upload_file_path.split(f"{folder_name}/")[1]
        subfolder_path = '/'.join(subfolder_path.split('/')[:-1])
        if subfolder_path:
            subfolder_path += '/'
    except IndexError:
        subfolder_path = ''

    return {
        "file_name": file_name,
        "subfolder_path": subfolder_path
    }


def create_upload_data(user_id: str, folder_id: str, file_info: Dict[str, str], content_type: str) -> Optional[Dict[str, str]]:
    """アップロード用データを作成"""
    try:
        file_name = file_info["file_name"]
        subfolder_path = file_info["subfolder_path"]

        s3_object_key = f"users_raw_files/{user_id}/{folder_id}/{subfolder_path}{file_name}"

        presigned_url = s3.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": BUCKET,
                "Key": s3_object_key,
                "ContentType": content_type,
            },
            ExpiresIn=300,
            HttpMethod="PUT",
        )

        return {
            "uploadFilePath": s3_object_key,
            "presignedUrl": presigned_url
        }
    except ClientError as e:
        logger.error(f"Error generating presigned URL: {str(e)}")
        return None


def put_content_data(upload_datas: Dict[str, str], user_id: str, folder_id: str, folder_name_suffix: str, schedule_name: str) -> Optional[Dict[str, str]]:
    """ユーザーコンテンツテーブルに記録"""
    timestamp = datetime.now(timezone(timedelta(hours=9))).isoformat()
    folder_size = 0
    for upload_data in upload_datas:
        folder_size += upload_data["fileSize"]
    item = {
        "PK": f"USER#{user_id}",
        "SK": f"FOLDER#{folder_id}",
        "type": "folder",
        "folderName": folder_name_suffix,
        "s3path": f"s3://{BUCKET}/{folder_name_suffix}",
        "uploadStatus": "UPLOADING",  # アップロード状態
        "uploadedFiles": 0,
        "expectedFiles": len(upload_datas),
        "indexStatus": "WAITING",  # インデックス作成状態
        "folderSize": folder_size,
        "timeoutScheduler": schedule_name,
        "created": timestamp,
    }
    user_content_table.put_item(Item=item)

    chat_id = shortuuid.uuid()
    item = {
        "PK": f"USER#{user_id}",
        "SK": f"CHAT#{folder_id}#{chat_id}",
        "type": "chat",
        "messages": [],
        "folderId": folder_id,
        "folderName": folder_name_suffix,
        "created": timestamp,
    }

    user_content_table.put_item(Item=item)


def create_scheduler(name: str, target_arn: str, role_arn: str, user_id: str, folder_id: str):
    timestamp = datetime.now(timezone.utc) + timedelta(minutes=5)
    iso_time = timestamp.replace(
        microsecond=0).isoformat().replace("+00:00", "")

    response = scheduler.create_schedule(
        Name=name,
        ScheduleExpression=f"at({iso_time})",
        FlexibleTimeWindow={"Mode": "OFF"},
        Target={
            "Arn": target_arn,
            "RoleArn": role_arn,
            "Input": json.dumps({
                "userId": user_id,
                "folderId": folder_id
            })
        }
    )
    return response


def build_response(status_code: int, body: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "*",
        },
        "body": json.dumps(body)
    }


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """メインのLambda関数ハンドラー"""
    try:
        if "requestContext" not in event or "authorizer" not in event["requestContext"]:
            return build_response(401, {"error": "Unauthorized"})

        user_id = event["requestContext"]["authorizer"]["claims"]["sub"]

        if 'body' not in event:
            return build_response(400, {"error": "Missing request body"})

        try:
            event_body = json.loads(event["body"])
        except json.JSONDecodeError:
            return build_response(400, {"error": "Invalid JSON body"})

        files = event_body.get("files")
        if not isinstance(files, list) or not files:
            return build_response(400, {"error": "Missing or invalid 'files' parameter"})

        upload_file_paths = []
        file_sizes = []

        for f in files:
            if not isinstance(f, dict) or "name" not in f or "size" not in f:
                return build_response(400, {"error": "Each file must have 'name' and 'size'"})
            upload_file_paths.append(f["name"])
            file_sizes.append(f["size"])

        # フォルダ名の取得
        folder_name = upload_file_paths[0].split("/")[0]
        if not folder_name:
            return build_response(400, {"error": "Invalid folder structure"})

        # 一意のフォルダ名を生成
        folder_name_suffix = generate_unique_folder_name(user_id, folder_name)
        folder_id = shortuuid.uuid()

        logger.info(
            f"Processing upload for user {user_id}, folder: {folder_name_suffix}")

        upload_datas = []
        skipped_files = []
        all_objects = []

        for idx, upload_file_path in enumerate(upload_file_paths):
            try:
                file_size = file_sizes[idx]

                if file_size > MAX_FILE_SIZE:
                    skipped_files.append({
                        "file": upload_file_path,
                        "reason": "File size exceeds limit"
                    })
                    continue

                file_info = process_file_path(upload_file_path, folder_name)
                file_extension = get_file_extension(file_info["file_name"])

                if file_extension not in CONTENT_TYPE_MAP:
                    skipped_files.append({
                        "file": file_info["file_name"],
                        "reason": f"Unsupported file type: {file_extension}"
                    })
                    continue

                content_type = CONTENT_TYPE_MAP[file_extension]

                upload_data = create_upload_data(
                    user_id, folder_id, file_info, content_type
                )

                if upload_data:
                    upload_data["fileSize"] = file_size
                    upload_datas.append(upload_data)

                    json_obj = {
                        "s3ObjectKey": upload_data["uploadFilePath"],
                        "folderName": folder_name_suffix,
                        "subfolderPath": file_info["subfolder_path"],
                        "fileName": file_info["file_name"],
                        "contentLength": file_size,
                        "contentType": content_type,
                        "fileExtension": file_extension
                    }
                    all_objects.append(json.dumps(
                        json_obj, ensure_ascii=False))

                    logger.info(
                        f"Generated presigned URL for: {file_info['file_name']}")
                else:
                    skipped_files.append({
                        "file": file_info["file_name"],
                        "reason": "Failed to generate presigned URL"
                    })

            except Exception as e:
                logger.error(
                    f"Error processing file {upload_file_path}: {str(e)}")
                skipped_files.append({
                    "file": upload_file_path,
                    "reason": str(e)
                })

        schedule_name = f"invoke-timeout-{folder_id}-{shortuuid.ShortUUID().random(length=4)}"
        create_scheduler(schedule_name, TIMEOUT_LAMBDA,
                         TIMEOUT_LAMBDA_INVOKE_ROLE, user_id, folder_id)

        put_content_data(upload_datas, user_id, folder_id,
                         folder_name_suffix, schedule_name)

        if all_objects:
            jsonl_all_objects = "\n".join(all_objects)
            s3.put_object(
                Bucket=BUCKET,
                Key=f"users/{user_id}/{folder_id}/allObjects.jsonl",
                Body=jsonl_all_objects.encode("utf-8")
            )

        response_body = {
            "folderNameSuffix": folder_name_suffix,
            "uploadDatas": upload_datas
        }

        if skipped_files:
            response_body["skippedFiles"] = skipped_files
            logger.warning(f"Skipped {len(skipped_files)} files")

        logger.info(
            f"Successfully processed {len(upload_datas)} files for upload")

        return build_response(200, response_body)

    except Exception as e:
        logger.error(f"Unexpected error in lambda_handler: {str(e)}")
        return build_response(500, {"error": "Internal server error"})
