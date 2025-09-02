import json
import boto3
import os

TASK_STATUS_TABLE = os.environ.get('TASK_STATUS_TABLE')
ddb = boto3.client('dynamodb')


def lambda_handler(event, context):
    group_id = event["groupId"]
    total_chunks = event["totalChunks"]

    response = ddb.query(
        TableName=TASK_STATUS_TABLE,
        KeyConditionExpression='PK = :groupId',
        ExpressionAttributeValues={':groupId': {'S': f'EMBEDDING#{group_id}'}}
    )

    all_done = False
    if response.get('Count') == total_chunks:
        all_done = True

    if all_done:
        return "SUCCEEDED"

    return "PROCESSING"
