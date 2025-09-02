import os
import boto3
from datetime import datetime, timedelta, timezone
from aws_lambda_powertools import Logger
from typing import Dict, Any
import urllib.parse
import shortuuid

logger = Logger()

# 環境変数の読み込み
REGION = os.environ.get("REGION")
USER_CONTENT_TABLE = os.environ.get("USER_CONTENT_TABLE")

# クライアント初期化
ddb = boto3.resource("dynamodb", region_name=REGION)

user_content_table = ddb.Table(USER_CONTENT_TABLE)


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event: Dict[str, Any], context):
    for record in event.get("Records", []):
        try:
            bucket = record["s3"]["bucket"]["name"]
            key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])

            parts = key.split('/')
            if len(parts) < 4 or parts[0] != 'users_raw_files':
                logger.warning(f"Invalid S3 key format: {key}")
                continue

            user_id = parts[1]
            folder_id = parts[2]
            file_name = parts[-1]
            try:
                subfolder_path = key.split(f"{folder_id}/")[1]
                subfolder_path = '/'.join(subfolder_path.split('/')[:-1])
                if subfolder_path:
                    subfolder_path += '/'
            except IndexError:
                subfolder_path = ''
            size = record["s3"]["object"]["size"]

            file_id = shortuuid.uuid()

            pk = f"USER#{user_id}"
            file_sk = f"FILE#{folder_id}#{file_id}"

            # 既にファイルが登録されているか確認 (同名のファイルが登録されている場合はスキップ)
            existing_item = user_content_table.get_item(
                Key={"PK": pk, "SK": file_sk})
            if "Item" in existing_item:
                logger.info(f"File already exists, skipping: {key}")
                continue

            # ファイル登録
            timestamp = datetime.now(timezone(timedelta(hours=9))).isoformat()
            item = {
                "PK": pk,
                "SK": file_sk,
                "fileName": file_name,
                "subfolderPath": subfolder_path,
                "type": "file",
                "size": size,
                "status": "UPLOADED",
                "created": timestamp
            }
            user_content_table.put_item(Item=item)
            logger.info(f"Registered file: {key}")

            # folder_table: uploadedFiles +1
            response = user_content_table.update_item(
                Key={"PK": f"USER#{user_id}", "SK": f"FOLDER#{folder_id}"},
                UpdateExpression="SET uploadedFiles = if_not_exists(uploadedFiles, :zero) + :inc",
                ExpressionAttributeValues={
                    ":zero": 0,
                    ":inc": 1
                },
                ReturnValues="ALL_NEW"
            )

        except Exception as e:
            logger.exception(f"Error processing record: {str(e)}")

    return {"statusCode": 200, "body": "Success"}
