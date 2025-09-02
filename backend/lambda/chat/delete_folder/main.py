import os
import json
import boto3
from typing import Dict, Any
from boto3.dynamodb.conditions import Key, Attr
from botocore.exceptions import ClientError
from aws_lambda_powertools import Logger

REGION = os.environ["REGION"]
USER_CONTENT_TABLE = os.environ["USER_CONTENT_TABLE"]
BUCKET = os.environ["BUCKET"]

ddb = boto3.resource("dynamodb", region_name=REGION)
table = ddb.Table(USER_CONTENT_TABLE)
s3 = boto3.client("s3")
logger = Logger()


def build_response(status_code: int, body: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,Authorization",
            "Access-Control-Allow-Methods": "OPTIONS,POST,GET,DELETE",
        },
        "body": json.dumps(body),
    }


def delete_objects_with_prefix(bucket: str, prefix: str) -> None:
    paginator = s3.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=bucket, Prefix=prefix)

    for page in pages:
        if 'Contents' in page:
            objects = [{'Key': obj['Key']} for obj in page['Contents']]
            s3.delete_objects(Bucket=bucket, Delete={'Objects': objects})


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event, context):

    try:
        user_id = event["requestContext"]["authorizer"]["claims"]["sub"]
        folder_id = event["pathParameters"]["folderId"]
        pk = f"USER#{user_id}"
        if not user_id or not folder_id:
            return build_response(400, {"message": "Missing required parameters: userId or folderId"})
    except KeyError as e:
        return build_response(400, {"message": f"Missing required parameter in event: {e}"})

    prefixes = [
        f'FOLDER#{folder_id}',
        f'FILE#{folder_id}',
        f'CHAT#{folder_id}'
    ]

    items = []

    for prefix in prefixes:
        response = table.query(
            KeyConditionExpression=Key('PK').eq(
                pk) & Key('SK').begins_with(prefix)
        )
        items.extend(response.get('Items', []))

    # 2. 該当フォルダおよび関連データを削除
    try:
        logger.info("Deleting DynamoDB items")
        with table.batch_writer() as batch:
            for item in items:
                batch.delete_item(Key={"PK": item["PK"], "SK": item["SK"]})
    except ClientError as e:
        logger.error(
            f"DynamoDB delete_item failed: {e.response['Error']['Message']}")
        return build_response(500, {"message": "Failed to delete chat to database"})

    # 3. S3データも削除
    try:
        logger.info("Deleting S3 objects")
        delete_objects_with_prefix(BUCKET, f"users/{user_id}/{folder_id}/")
        delete_objects_with_prefix(
            BUCKET, f"users_raw_files/{user_id}/{folder_id}/")
    except ClientError as e:
        logger.error(
            f"S3 delete_objects failed: {e.response['Error']['Message']}")
        return build_response(500, {"message": "Failed to delete objects"})

    return build_response(200, {})
