import json
import boto3
from boto3.dynamodb.conditions import Key
import os
from aws_lambda_powertools import Logger

TASK_STATUS_TABLE = os.environ["TASK_STATUS_TABLE"]
dynamodb = boto3.resource('dynamodb')
task_status_table = dynamodb.Table(TASK_STATUS_TABLE)
logger = Logger()

@logger.inject_lambda_context(log_event=True)
def lambda_handler(event, context):
    # event_body = json.loads(event['body'])
    user_id = event["requestContext"]["authorizer"]["claims"]["sub"]
    request_id = event["pathParameters"]['requestId']

    response = task_status_table.query(
        KeyConditionExpression=Key('PK').eq(f"REQUEST#{request_id}" )& Key('SK').begins_with(f'USER#{user_id}')
    )
    if response :
        item = response["Items"][0]
        

    return {
        'statusCode': 200,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "*",
        },
        'body': json.dumps(item)
    }
