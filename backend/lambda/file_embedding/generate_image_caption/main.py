import boto3
import json
import os
from botocore.exceptions import ClientError, BotoCoreError
from aws_lambda_powertools import Logger
from typing import Dict, Any, List

# 環境変数
REGION = os.environ['REGION']
TEXT_QUEUE = os.environ['TEXT_QUEUE']
MODEL_ID = os.environ['MODEL_ID']
BUCKET = os.environ['BUCKET']
ACCOUNT = os.environ['ACCOUNT']
MAX_RETRIES = 3

# AWSクライアント
sqs = boto3.client('sqs', region_name=REGION)
bedrock = boto3.client('bedrock-runtime', region_name=REGION)

logger = Logger()


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event: Dict[str, Any], context):
    for record in event.get("Records", []):
        try:
            body = record.get("body")
            task = json.loads(body) if isinstance(body, str) else body
            uri = f"s3://{BUCKET}/{task.get('s3ImageObjectKey')}"

            request_body = build_request_body(task, uri)

            response = invoke_bedrock_with_retries(
                request_body, task['s3ImageObjectKey'])
            caption = extract_caption_from_response(response)

            send_caption_to_queue(task, caption)

        except Exception as e:
            logger.error(f"Error processing record: {e}", exc_info=True)
            return {'status': 'error', 'message': str(e)}

    return {'status': 'success', 'message': 'Caption generated and sent to TEXT_QUEUE'}


def build_request_body(task: Dict[str, Any], uri: str) -> Dict[str, Any]:
    user_prompt = (
        f"\n\nDocument file name: {task['subfolderPath']}{task['fileName']}\n"
        "This image is extracted from a document and may contain text, figures, tables, or screenshots of the interface. "
        "Please create a clear and concise Japanese caption describing the content, no more than 500 characters."
    )

    return {
        "schemaVersion": "messages-v1",
        "system": [
            {
                "text": (
                    'You are a professional image caption creator. Please create descriptive and natural Japanese captions based on the images and related information provided by users. '
                    'Captions should include the following: '
                    '- String displayed in the image, '
                    '- A description of what you see in the image, '
                    '- Relevant background information (if available). '
                    'Please do not guess and omit any unknown parts.'
                )
            }
        ],
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "image": {
                            "format": "png",
                            "source": {
                                "s3Location": {
                                    "uri": uri,
                                    "bucketOwner": ACCOUNT
                                }
                            }
                        }
                    },
                    {"text": user_prompt}
                ]
            }
        ],
        "inferenceConfig": {
            "max_new_tokens": 300,
            "top_p": 0.1,
            "top_k": 20,
            "temperature": 0.3
        }
    }


def invoke_bedrock_with_retries(body: Dict[str, Any], s3_key: str) -> Dict[str, Any]:
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = bedrock.invoke_model(
                body=json.dumps(body),
                modelId=MODEL_ID,
                accept="application/json",
                contentType="application/json"
            )
            logger.info(f"Successfully generated caption for: {s3_key}")
            return json.loads(response['body'].read().decode('utf-8'))
        except (ClientError, BotoCoreError) as e:
            logger.warning(f"Attempt {attempt} failed: {e}")
            if attempt == MAX_RETRIES:
                raise Exception(
                    f"Failed to invoke Bedrock after {MAX_RETRIES} attempts: {e}")


def extract_caption_from_response(response: Dict[str, Any]) -> str:
    try:
        return response['output']['message']['content'][0]['text']
    except (KeyError, IndexError, TypeError) as e:
        raise ValueError(f"Invalid response structure: {e}")


def send_caption_to_queue(task: Dict[str, Any], caption: str) -> None:
    message = {
        'groupId': task['groupId'],
        'taskId': task['taskId'],
        's3ObjectKey': task['s3ObjectKey'],
        'userId': task['userId'],
        'folderId': task['folderId'],
        'folderName': task['folderName'],
        'subfolderPath': task['subfolderPath'],
        'fileName': task['fileName'],
        's3ImageObjectKey': task['s3ImageObjectKey'],
        'text': caption,
        'index': task['index'],
        'type': 'image'
    }

    for attempt in range(MAX_RETRIES):
        try:
            sqs.send_message(
                QueueUrl=TEXT_QUEUE,
                MessageBody=json.dumps(message)
            )
            logger.info("Successfully sent message to TEXT_QUEUE")
            return
        except (ClientError, BotoCoreError) as e:
            logger.warning(f"Attempt {attempt + 1} failed: {e}")
            if attempt == MAX_RETRIES - 1:
                raise Exception(
                    f"Failed to send message after {MAX_RETRIES} attempts: {e}")
