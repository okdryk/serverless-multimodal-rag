import json
import boto3
from boto3.dynamodb.conditions import Key
import os
from aws_lambda_powertools import Logger

TASK_STATUS_TABLE_NAME = os.environ["TASK_STATUS_TABLE"]

dynamodb = boto3.resource("dynamodb")
task_status_table = dynamodb.Table(TASK_STATUS_TABLE_NAME)
logger = Logger()


def get_search_results(group_id):
    """Get search results from the task status table."""
    response = task_status_table.query(
        KeyConditionExpression=Key('PK').eq(f'SEARCH#{group_id}')
    )
    return response["Items"]


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event, context):
    """Get the top 5 most similar chunks for a given user and folder."""
    user_id = event["userId"]
    folder_id = event["folderId"]
    group_id = event["groupId"]

    search_results = get_search_results(group_id)

    # Combine the search results from all index files
    all_matches = []
    for result_entry in search_results:
        file_name = result_entry["fileName"]
        subfolder_path = result_entry["subfolderPath"]

        for r in result_entry["results"]:
            all_matches.append({
                "score": r["score"],
                "userId": user_id,
                "folderId": folder_id,
                "subfolderPath": subfolder_path,
                "fileName": file_name,
                "chunkIndex": r["index"]
            })

    # Sort the search results by score in descending order and get the top 5
    top_5_chunks = sorted(all_matches, key=lambda x: x["score"], reverse=True)[:5]

    return {
        "userId": user_id,
        "folderId": folder_id,
        "top5Chunks": top_5_chunks
    }

