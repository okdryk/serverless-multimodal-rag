import io
import os
from pypdf import PdfReader
from docx import Document
from pptx import Presentation
from openpyxl import load_workbook
from openpyxl.drawing.image import Image as XLImage
import hashlib
from PIL import Image


def convert_to_rgb_with_white_bg(img: Image.Image) -> Image.Image:
    if img.mode in ("RGBA", "LA"):
        background = Image.new("RGB", img.size, (255, 255, 255))
        background.paste(img, mask=img.split()[-1])
        return background
    return img.convert("RGB")


def is_mostly_white(img: Image.Image, threshold_ratio=0.98, white_pixel_thresh=240) -> bool:
    img = img.convert("RGB")
    img = img.resize((50, 50))  # 縮小して高速チェック
    pixels = img.getdata()
    total_pixels = len(pixels)
    white_pixels = sum(1 for px in pixels if all(
        c > white_pixel_thresh for c in px))
    return (white_pixels / total_pixels) > threshold_ratio


def get_image_hash(img: Image.Image) -> str:
    img = img.convert("RGB").resize((64, 64))  # 縮小して軽量化
    return hashlib.md5(img.tobytes()).hexdigest()


def extract_images_from_pdf(pdf_path: str, output_dir: str) -> bool:
    seen_hashes = set()
    os.makedirs(output_dir, exist_ok=True)
    reader = PdfReader(pdf_path)
    image_saved = False

    for page_num, page in enumerate(reader.pages, start=1):
        for count, image_file_object in enumerate(page.images, start=1):
            img = Image.open(io.BytesIO(image_file_object.data))
            img = convert_to_rgb_with_white_bg(img)
            if img.width < 100 or img.height < 100:
                continue

            if is_mostly_white(img):
                continue

            img_hash = get_image_hash(img)
            if img_hash in seen_hashes:
                continue
            seen_hashes.add(img_hash)

            format = "PNG"
            ext = "png"

            filename = f"page{page_num}_img{count}.{ext}"
            filepath = os.path.join(output_dir, filename)
            img.save(filepath, format=format)

            image_saved = True

    return image_saved


def extract_images_from_pptx(pptx_path: str, output_dir: str) -> bool:
    seen_hashes = set()
    prs = Presentation(pptx_path)
    os.makedirs(output_dir, exist_ok=True)
    image_saved = False

    for slide_idx, slide in enumerate(prs.slides, start=1):
        for shape_idx, shape in enumerate(slide.shapes, start=1):
            if shape.shape_type == 13:  # PICTURE
                try:
                    img_data = shape.image.blob
                    img = Image.open(io.BytesIO(img_data))
                    img = convert_to_rgb_with_white_bg(img)

                    if img.width < 100 or img.height < 100:
                        continue
                    if is_mostly_white(img):
                        continue

                    img_hash = get_image_hash(img)
                    if img_hash in seen_hashes:
                        continue
                    seen_hashes.add(img_hash)

                    filename = f"{os.path.splitext(os.path.basename(pptx_path))[0]}_slide{slide_idx}_img{shape_idx}.png"
                    img.save(os.path.join(output_dir, filename), format="PNG")

                    image_saved = True
                except Exception as e:
                    print(
                        f"Error processing image {shape_idx} in slide {slide_idx}: {e}")

    return image_saved


def extract_images_from_xlsx(excel_path: str, output_dir: str) -> bool:
    seen_hashes = set()
    wb = load_workbook(excel_path)
    image_saved = False

    for sheet_name in wb.sheetnames:
        sheet = wb[sheet_name]
        for idx, image in enumerate(sheet._images, start=1):
            if isinstance(image, XLImage):
                try:
                    if hasattr(image, "_data") and image._data:
                        img_data = image._data()
                        img = Image.open(io.BytesIO(img_data))
                        filename = f"{os.path.splitext(os.path.basename(excel_path))[0]}_{sheet_name}_img{idx}.png"

                        img = convert_to_rgb_with_white_bg(img)

                        if img.width < 100 or img.height < 100:
                            continue
                        if is_mostly_white(img):
                            continue

                        img_hash = get_image_hash(img)
                        if img_hash in seen_hashes:
                            continue
                        seen_hashes.add(img_hash)

                        os.makedirs(output_dir, exist_ok=True)
                        img.save(os.path.join(
                            output_dir, filename), format="PNG")

                        image_saved = True

                except Exception as e:
                    print(
                        f"Error processing image {idx} in sheet '{sheet_name}': {e}")

    return image_saved


def extract_images_from_docx(docx_path: str, output_dir: str) -> bool:
    """Wordファイルから画像を抽出"""
    seen_hashes = set()
    os.makedirs(output_dir, exist_ok=True)
    doc = Document(docx_path)
    image_saved = False

    for rel_id, rel in doc.part._rels.items():
        if "image" in rel.reltype:
            try:
                image_data = rel.target_part.blob
                img = Image.open(io.BytesIO(image_data))
                img = convert_to_rgb_with_white_bg(img)

                if img.width < 100 or img.height < 100:
                    continue
                if is_mostly_white(img):
                    continue

                img_hash = get_image_hash(img)
                if img_hash in seen_hashes:
                    continue
                seen_hashes.add(img_hash)

                filename = f"{os.path.splitext(os.path.basename(docx_path))[0]}_{rel_id}.png"
                img.save(os.path.join(output_dir, filename), format="PNG")
                image_saved = True
            except Exception as e:
                print(f"Error processing image {rel_id}: {e}")

    return image_saved
