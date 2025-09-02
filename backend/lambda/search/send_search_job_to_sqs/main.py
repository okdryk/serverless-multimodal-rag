import json
import boto3
import shortuuid
import urllib.parse
import os

BUCKET = os.environ["BUCKET"]
QUEUE = os.environ["QUEUE"]

s3_client = boto3.client('s3')
sqs_client = boto3.client('sqs')

def lambda_handler(event, context):
    user_id = event['userId']
    folder_id = event['folderId']
    query_vector = event['queryVector']
    
    base_prefix = f"users/{user_id}/{folder_id}/indexes/"
    group_id = shortuuid.uuid()

    response = s3_client.list_objects_v2(Bucket=BUCKET, Prefix=base_prefix)
    contents = response.get('Contents', [])
    total_indexes = 0

    for obj in contents:
        key = obj['Key']
        if key.endswith('/') or key.endswith('.metadata.json'):
            continue  # フォルダは無視

        relative_path = key[len(base_prefix):]
        file_name = relative_path.split('/')[-1]
        subfolder_path = '/'.join(relative_path.split('/')[:-1])
        if subfolder_path:
            subfolder_path += '/'

        total_indexes += 1

        # 拡張子 .index を除いた名前（元ファイル名）
        original_file_name = file_name.replace('.index', '')

        # メッセージ作成
        message = {
            "groupId": group_id,
            "taskId": shortuuid.uuid(),
            "s3ObjectKey": key,
            "userId": user_id,
            "folderId": folder_id,
            "subfolderPath": subfolder_path,
            "fileName": original_file_name,
            "queryVector": query_vector
        }

        sqs_client.send_message(
            QueueUrl=QUEUE,
            MessageBody=json.dumps(message)
        )

    return {
        "statusCode": 200,
        "groupId": group_id,
        "totalIndexes": total_indexes
    }
