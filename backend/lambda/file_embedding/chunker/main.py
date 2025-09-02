import os
import json
import shortuuid
import boto3
from pypdf import PdfReader
from docx import Document
from pptx import Presentation
from openpyxl import load_workbook
from aws_lambda_powertools import Logger
from utils.common import (
    extract_path,
    chunk_text_by_sentence,
    remove_blank_lines,
    remove_blank_lines_preserve_blocks,
    split_into_sections_by_headings,
    merge_sections_by_size,
)
from utils.image import (
    extract_images_from_pdf,
    extract_images_from_pptx,
    extract_images_from_xlsx,
    extract_images_from_docx
)

REGION = os.environ.get("REGION")
BUCKET = os.environ.get("BUCKET")
TEXT_QUEUE = os.environ.get("TEXT_QUEUE")
IMAGE_QUEUE = os.environ.get("IMAGE_QUEUE")
MAX_CHUNK_SIZE = int(os.environ["MAX_CHUNK_SIZE"])

s3 = boto3.client("s3")
sqs = boto3.client("sqs", region_name=REGION)
logger = Logger()


def download_s3_file(s3_key: str, local_path: str):
    s3.download_file(BUCKET, s3_key, local_path)


def extract_text_from_pdf(path: str) -> str:
    reader = PdfReader(path)
    text = ""
    for page in reader.pages:
        page_text = page.extract_text()
        if page_text:
            text += remove_blank_lines(page_text) + "\n"
    return text


def extract_text_from_docx(path: str) -> str:
    doc = Document(path)
    text = ""
    for para in doc.paragraphs:
        if para.text:
            text += remove_blank_lines(para.text) + "\n"
    return text


def extract_text_from_xlsx(path: str) -> str:
    wb = load_workbook(filename=path, data_only=True)
    text = ""
    for sheet in wb.worksheets:
        for row in sheet.iter_rows(values_only=True):
            row_text = " ".join(str(cell) for cell in row if cell is not None)
            cleaned = remove_blank_lines(row_text)
            if cleaned:
                text += cleaned + "\n"
    return text


def extract_text_from_md(path: str) -> list[str]:
    with open(path, encoding="utf-8") as f:
        md_text = f.read()
    cleaned_lines = remove_blank_lines_preserve_blocks(md_text.splitlines())
    sections = split_into_sections_by_headings(cleaned_lines)
    return merge_sections_by_size(sections)


def extract_text_from_pptx(path: str) -> str:
    prs = Presentation(path)
    text = ""
    for slide in prs.slides:
        for shape in slide.shapes:
            if hasattr(shape, "text") and shape.text:
                text += remove_blank_lines(shape.text) + "\n"
    return text


def extract_images(file_ext: str, path: str, output_dir: str) -> bool:
    if file_ext == ".pdf":
        return extract_images_from_pdf(path, output_dir)
    elif file_ext == ".pptx":
        return extract_images_from_pptx(path, output_dir)
    elif file_ext == ".xlsx":
        return extract_images_from_xlsx(path, output_dir)
    elif file_ext == ".docx":
        return extract_images_from_docx(path, output_dir)
    return False


def upload_images_to_s3_and_send_sqs(user_id, folder_id, subfolder_path, file_name, group_id, s3_object_key, folder_name, start_index):
    images_dir = "/tmp/images"
    idx = start_index

    for image_file in os.listdir(images_dir):
        image_path = os.path.join(images_dir, image_file)
        with open(image_path, "rb") as f:
            image_data = f.read()
        key = f"users/{user_id}/{folder_id}/images/{subfolder_path}{file_name}/{image_file}"
        s3.put_object(
            Bucket=BUCKET,
            Key=key,
            Body=image_data,
            ContentType="image/png",
        )

    for image_file in os.listdir(images_dir):
        key = f"users/{user_id}/{folder_id}/images/{subfolder_path}{file_name}/{image_file}"
        message = {
            "groupId": group_id,
            "taskId": shortuuid.uuid(),
            "s3ObjectKey": s3_object_key,
            "userId": user_id,
            "folderId": folder_id,
            "folderName": folder_name,
            "subfolderPath": subfolder_path,
            "fileName": file_name,
            "s3ImageObjectKey": key,
            "index": idx,
            "type": "image",
        }
        sqs.send_message(QueueUrl=IMAGE_QUEUE, MessageBody=json.dumps(message))
        idx += 1
    return idx


@logger.inject_lambda_context(log_event=True)
def lambda_handler(event, context):
    s3_object_key = event["s3ObjectKey"]
    user_id = event["userId"]
    folder_id = event["folderId"]
    folder_name = event["folderName"]
    file_extension = event["fileExtension"]

    file_name = s3_object_key.split("/")[-1]
    subfolder_path = extract_path(s3_object_key, folder_id)
    local_path = f"/tmp/{file_name}"

    try:
        download_s3_file(s3_object_key, local_path)
    except Exception as e:
        return {
            "status": "error",
            "message": f"Failed to download file from S3: {str(e)}",
            "userId": user_id,
            "folderId": folder_id,
            "folderName": folder_name,
            "s3ObjectKey": s3_object_key,
        }

    try:
        if file_extension == ".pdf":
            all_text = extract_text_from_pdf(local_path)
            chunks = chunk_text_by_sentence(all_text)
        elif file_extension == ".docx":
            all_text = extract_text_from_docx(local_path)
            chunks = chunk_text_by_sentence(all_text)
        elif file_extension == ".xlsx":
            all_text = extract_text_from_xlsx(local_path)
            chunks = chunk_text_by_sentence(all_text)
        elif file_extension == ".md":
            chunks = extract_text_from_md(local_path)
        elif file_extension == ".pptx":
            all_text = extract_text_from_pptx(local_path)
            chunks = chunk_text_by_sentence(all_text)
        elif file_extension == ".txt":
            with open(local_path, encoding="utf-8") as f:
                all_text = f.read()
            chunks = chunk_text_by_sentence(all_text)
        else:
            chunks = []
    except Exception as e:
        return {
            "status": "error",
            "message": f"Failed to read the downloaded file: {str(e)}",
            "userId": user_id,
            "folderId": folder_id,
            "folderName": folder_name,
            "s3ObjectKey": s3_object_key,
        }

    group_id = shortuuid.uuid()
    for idx, chunk in enumerate(chunks):
        message = {
            "groupId": group_id,
            "taskId": shortuuid.uuid(),
            "s3ObjectKey": s3_object_key,
            "userId": user_id,
            "folderId": folder_id,
            "folderName": folder_name,
            "subfolderPath": subfolder_path,
            "fileName": file_name,
            "text": chunk,
            "index": idx,
            "type": "text",
        }
        sqs.send_message(QueueUrl=TEXT_QUEUE, MessageBody=json.dumps(message))

    idx = len(chunks)
    images_extracted = extract_images(
        file_extension, local_path, "/tmp/images")

    if images_extracted:
        idx = upload_images_to_s3_and_send_sqs(
            user_id, folder_id, subfolder_path, file_name, group_id, s3_object_key, folder_name, idx
        )

    return {
        "status": "success",
        "userId": user_id,
        "folderId": folder_id,
        "folderName": folder_name,
        "fileName": file_name,
        "subfolderPath": subfolder_path,
        "s3ObjectKey": s3_object_key,
        "totalChunks": idx,
        "groupId": group_id,
    }
