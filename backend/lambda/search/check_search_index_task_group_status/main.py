import json
import boto3
import os

TASK_STATUS_TABLE = os.environ.get('TASK_STATUS_TABLE')
ddb = boto3.client('dynamodb')


def lambda_handler(event, context):
    group_id = event["groupId"]
    total_indexes = event["totalIndexes"]

    response = ddb.query(
        TableName=TASK_STATUS_TABLE,
        KeyConditionExpression='PK = :PK',
        ExpressionAttributeValues={':PK': {'S':f'SEARCH#{group_id}'}}
    )

    all_done = False
    if response.get('Count') == total_indexes:
        all_done = True

    if all_done:
        return "SUCCEEDED"

    return "PROCESSING"
