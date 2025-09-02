import json
import os
import boto3
from boto3.dynamodb.types import TypeDeserializer
from aws_lambda_powertools import Logger
from botocore.exceptions import ClientError

logger = Logger()

REGION = os.environ["REGION"]
STATE_MACHINE = os.environ["STATE_MACHINE"]
USER_CONTENT_TABLE = os.environ["USER_CONTENT_TABLE"]

stepfunctions = boto3.client('stepfunctions', region_name=REGION)
dynamodb = boto3.resource('dynamodb', region_name=REGION)
user_content_table = dynamodb.Table(USER_CONTENT_TABLE)
scheduler = boto3.client('scheduler', region_name=REGION)
deserializer = TypeDeserializer()


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event, context):
    for record in event.get("Records", []):
        if record.get("eventName") not in ("MODIFY"):
            continue

        new_image = record.get("dynamodb", {}).get("NewImage", {})
        if not new_image:
            continue

        # DynamoDB Streams形式を通常の辞書に変換
        item = {k: deserializer.deserialize(v) for k, v in new_image.items()}

        PK = item.get("PK")
        SK = item.get("SK")
        user_id = PK.split("#")[1]
        folder_id = SK.split("#")[1]
        folder_name = item.get("folderName", "")
        uploaded_files = item.get("uploadedFiles", 0)
        expected_files = item.get("expectedFiles", 0)
        index_status = item.get("indexStatus", "WAITING")
        timeoutScheduler = item.get("timeoutScheduler", "")

        logger.info(
            f"Checking folder {SK} for user {PK}: folder={folder_name}, uploaded={uploaded_files}, expected={expected_files}, status={index_status}")

        if expected_files == 0:
            logger.info("Expected files is 0, skipping execution.")
            continue

        if uploaded_files >= expected_files and index_status == "WAITING":
            try:
                # 条件付き更新で重複実行防止
                user_content_table.update_item(
                    Key={
                        'PK': PK,
                        'SK': SK
                    },
                    UpdateExpression='SET indexStatus = :processing ,uploadStatus = :uploaded',
                    ConditionExpression='indexStatus = :waiting',
                    ExpressionAttributeValues={
                        ':processing': 'PROCESSING',
                        ':waiting': 'WAITING',
                        ':uploaded': 'UPLOADED'
                    }
                )

                input_data = {
                    "userId": user_id,
                    "folderId": folder_id,
                }

                response = stepfunctions.start_execution(
                    stateMachineArn=STATE_MACHINE,
                    input=json.dumps(input_data)
                )
                logger.info(
                    f"Step Function started: {response['executionArn']}")

                scheduler.delete_schedule(Name=timeoutScheduler)
                logger.info(f"Scheduler deleted: {timeoutScheduler}")

            except ClientError as e:
                if e.response['Error']['Code'] == 'ConditionalCheckFailedException':
                    logger.warning(
                        f"indexStatus is already updated for folder {SK}, skipping execution.")
                else:
                    logger.error(f"Unexpected error: {e}")
        else:
            logger.info("Conditions not met for FAISS start.")

    return {
        'statusCode': 200,
        'body': json.dumps('Stream processed.')
    }
