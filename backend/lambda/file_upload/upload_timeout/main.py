import boto3
import os
import json
from boto3.dynamodb.conditions import Key, Attr
from aws_lambda_powertools import Logger
from pathlib import Path

REGION = os.environ["REGION"]
USER_CONTENT_TABLE = os.environ["USER_CONTENT_TABLE"]
BUCKET = os.environ["BUCKET"]

ddb = boto3.resource("dynamodb", region_name=REGION)
table = ddb.Table(USER_CONTENT_TABLE)
s3 = boto3.client('s3')
logger = Logger()


def delete_objects_with_prefix(bucket, prefix):
    paginator = s3.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=bucket, Prefix=prefix)

    for page in pages:
        if 'Contents' in page:
            objects = [{'Key': obj['Key']} for obj in page['Contents']]
            s3.delete_objects(Bucket=bucket, Delete={'Objects': objects})


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event, context):
    event = json.loads(event["body"])
    user_id = event["userId"]
    folder_id = event["folderId"]
    pk = f"USER#{user_id}"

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
    logger.info("Deleting DynamoDB items")
    with table.batch_writer() as batch:
        for item in items:
            batch.delete_item(Key={"PK": item["PK"], "SK": item["SK"]})

    # 3. S3データも削除
    logger.info("Deleting S3 objects")
    delete_objects_with_prefix(BUCKET, f"users/{user_id}/{folder_id}/")
    delete_objects_with_prefix(
        BUCKET, f"users_raw_files/{user_id}/{folder_id}/")

    return
