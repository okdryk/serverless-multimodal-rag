import os
import json
import boto3
from boto3.dynamodb.conditions import Key
from typing import Dict, Any
import decimal
from aws_lambda_powertools import Logger

logger = Logger()

# 安全に環境変数を取得
REGION = os.getenv("REGION", "ap-northeast-1")
USER_CONTENT_TABLE = os.getenv("USER_CONTENT_TABLE")

# リソース初期化
ddb = boto3.resource("dynamodb", region_name=REGION)
table = ddb.Table(USER_CONTENT_TABLE)


class DecimalEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, decimal.Decimal):
            # 整数の場合はint、それ以外はfloatに変換
            if obj % 1 == 0:
                return int(obj)
            else:
                return float(obj)
        return super(DecimalEncoder, self).default(obj)


def build_response(status_code: int, body: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Allow-Methods": "*",
        },
        "body": json.dumps(body, cls=DecimalEncoder),
    }


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event, context):
    try:
        user_id = event["requestContext"]["authorizer"]["claims"]["sub"]
    except KeyError:
        logger.error("User ID not found in request context.")
        return build_response(400, {"message": "Missing required parameter: userId"})

    pk = f"USER#{user_id}"

    try:
        response = table.query(KeyConditionExpression=Key("PK").eq(pk))
        items = response.get("Items", [])
    except Exception as e:
        logger.exception("DynamoDB query failed.")
        return build_response(500, {"message": "Internal server error"})

    folders = {}

    for item in items:
        sk = item["SK"]
        if sk.startswith("FOLDER#"):
            folder_id = sk.split("#")[1]
            folders[folder_id] = {
                "folderId": folder_id,
                "folderName": item.get("folderName", ""),
                "folderSize": item.get("folderSize", 0),
                "uploadStatus": item.get("uploadStatus", ""),
                "indexStatus": item.get("indexStatus", ""),
                "chats": [],
                "files": [],
                "created": item.get("created", "")
            }

    for item in items:
        sk = item["SK"]
        if sk.startswith("CHAT#"):
            parts = sk.split("#")
            if len(parts) >= 3:
                folder_id, chat_id = parts[1], parts[2]
                if folder_id in folders:
                    folders[folder_id]["chats"].append({
                        "chatId": chat_id,
                        "created": item.get("created", "")
                    })
        elif sk.startswith("FILE#"):
            parts = sk.split("#")
            if len(parts) >= 2:
                folder_id, file_id = parts[1], parts[2]
                if folder_id in folders:
                    folders[folder_id]["files"].append({
                        "fileId": file_id,
                        "fileName": item.get("fileName", ""),
                        "subfolderPath": item.get("subfolderPath", ""),
                        "fileSize": item.get("fileSize", 0),
                        "created": item.get("created", "")
                    })

    # チャットを並べ替え
    for folder in folders.values():
        folder["chats"].sort(key=lambda x: x["created"], reverse=True)

    # フォルダを並べ替え（最も新しいチャットの作成日時順）
    sorted_folders = sorted(
        folders.values(),
        key=lambda f: f["chats"][0]["created"] if f["chats"] else "",
        reverse=True
    )

    return build_response(200, sorted_folders)
