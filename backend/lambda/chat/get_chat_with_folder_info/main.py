import os
import json
from typing import Dict, Any
import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from aws_lambda_powertools import Logger

try:
    REGION = os.environ["REGION"]
    USER_CONTENT_TABLE = os.environ["USER_CONTENT_TABLE"]
except KeyError as e:
    raise RuntimeError(f"Missing environment variable: {e}")

ddb = boto3.resource("dynamodb", region_name=REGION)
table = ddb.Table(USER_CONTENT_TABLE)
logger = Logger()


def build_response(status_code: int, body: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,Authorization",
            "Access-Control-Allow-Methods": "OPTIONS,POST,GET",
        },
        "body": json.dumps(body, default=str),
    }


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event, context):
    try:
        user_id = event["requestContext"]["authorizer"]["claims"]["sub"]
        path_params = event.get("pathParameters") or {}
        folder_id = path_params.get("folderId")
        chat_id = path_params.get("chatId")

        if not (user_id and folder_id and chat_id):
            return build_response(400, {"message": "Missing required path parameters"})
    except KeyError as e:
        return build_response(400, {"message": f"Missing required key: {e}"})

    pk = f"USER#{user_id}"

    try:
        chat_result = table.get_item(
            Key={"PK": pk, "SK": f"CHAT#{folder_id}#{chat_id}"})
        chat_item = chat_result.get("Item")
        if not chat_item:
            return build_response(404, {"message": "Chat not found"})

        folder_result = table.get_item(
            Key={"PK": pk, "SK": f"FOLDER#{folder_id}"})
        folder_item = folder_result.get("Item")
        if not folder_item:
            return build_response(404, {"message": "Folder not found"})

        query_chats_result = table.query(
            KeyConditionExpression=Key("PK").eq(pk) & Key(
                "SK").begins_with(f"CHAT#{folder_id}#")
        )

        query_files_result = table.query(
            KeyConditionExpression=Key("PK").eq(pk) & Key(
                "SK").begins_with(f"FILE#{folder_id}#")
        )

    except ClientError as e:
        logger.error(f"DynamoDB error: {e.response['Error']['Message']}")
        return build_response(500, {"message": "Internal server error"})

    chat_created = chat_item.get("created")
    messages = chat_item.get("messages")

    folder_name = folder_item.get("folderName")
    folder_size = folder_item.get("folderSize")
    folder_created = folder_item.get("created")

    chats = [
        {
            "chatId": item["SK"].split("#")[2],
            "created": item.get("created")
        }
        for item in query_chats_result.get("Items", [])
    ]
    chats.sort(key=lambda x: x["created"], reverse=True)

    files = [
        {
            "fileId": item["SK"].split("#")[2],
            "fileName": item.get("fileName"),
            "subfolderPath": item.get("subfolderPath"),
            "fileSize": item.get("fileSize"),
            "created": item.get("created")
        }
        for item in query_files_result.get("Items", [])
    ]

    if not folder_name:
        return build_response(404, {"message": "Folder not found"})

    if not chat_created:
        return build_response(404, {"message": "Chat not found"})

    chats.sort(key=lambda x: x["created"], reverse=True)

    # --- レスポンス作成 ---
    response_data = {
        "chatId": chat_id,
        "created": chat_created,
        "messages": messages,
        "folder": {
            "folderId": folder_id,
            "folderName": folder_name,
            "folderSize": folder_size,
            "created": folder_created,
            "chats": chats,
            "files": files
        },
    }

    return build_response(200, response_data)
