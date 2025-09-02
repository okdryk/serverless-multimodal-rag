import os
import json
from datetime import datetime, timezone, timedelta
from typing import Dict, Any
import boto3
from botocore.exceptions import ClientError
import shortuuid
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
        "body": json.dumps(body),
    }


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event, context):
    """新しいチャットを追加する"""

    try:
        user_id = event["requestContext"]["authorizer"]["claims"]["sub"]
        folder_id = event.get("pathParameters", {}).get("folderId")
        if not user_id or not folder_id:
            return build_response(400, {"message": "Missing required parameters: userId or folderId"})
    except KeyError as e:
        return build_response(400, {"message": f"Missing required parameter in event: {e}"})

    chat_id = shortuuid.uuid()
    timestamp = datetime.now(timezone(timedelta(hours=9))).isoformat()

    chat_item = {
        "PK": f"USER#{user_id}",
        "SK": f"CHAT#{folder_id}#{chat_id}",
        "type": "chat",
        "created": timestamp,
        "messages": [],
    }

    try:
        table.put_item(Item=chat_item)
        logger.info(f"Chat created: {chat_item['SK']}")
    except ClientError as e:
        logger.error(
            f"DynamoDB put_item failed: {e.response['Error']['Message']}")
        return build_response(500, {"message": "Failed to add chat to database"})

    response_body = {
        "chatId": chat_id,
        "created": timestamp,
        "messages": [],
        "folder": {"folderId": folder_id},
    }
    return build_response(200, response_body)
