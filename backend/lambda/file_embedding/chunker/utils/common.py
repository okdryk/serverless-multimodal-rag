import re
import os

MAX_CHUNK_SIZE = int(os.environ["MAX_CHUNK_SIZE"])


def extract_path(full_path, folder_id):
    before, _, after = full_path.partition(f"{folder_id}/")
    if "/" in after:
        parts = after.split("/")
        return "/".join(parts[:-1]) + "/" if len(parts) > 1 else ""
    else:
        return ""


def chunk_text_by_sentence(text, max_chunk_size=MAX_CHUNK_SIZE):
    sentences = re.findall(r'[^。！？.!?]*[。！？.!?]?', text)
    sentences = [s.strip() for s in sentences if s.strip()]

    chunks = []
    current_chunk = []

    for sent in sentences:
        current_chunk.append(sent)
        if sum(len(s) for s in current_chunk) > max_chunk_size:
            chunks.append("".join(current_chunk[:-1]))
            current_chunk = [current_chunk[-1]]

    if current_chunk:
        chunks.append("".join(current_chunk))

    return chunks


def remove_blank_lines(text):
    return "\n".join(line for line in text.splitlines() if line.strip())


def remove_blank_lines_preserve_blocks(lines):
    cleaned_lines = []
    in_code_block = False

    for line in lines:
        stripped = line.strip()

        if stripped.startswith("```"):
            in_code_block = not in_code_block
            cleaned_lines.append(line)
            continue

        if in_code_block or stripped:
            cleaned_lines.append(line)

    return "\n".join(cleaned_lines)


def split_into_sections_by_headings(lines):
    sections = []
    current_section = []

    for line in lines:
        if re.match(r'^#{1,6} ', line):
            if current_section:
                sections.append(current_section)
                current_section = []
        current_section.append(line)

    if current_section:
        sections.append(current_section)

    return sections


def merge_sections_by_size(sections, max_chunk_size=MAX_CHUNK_SIZE):
    chunks = []
    current_chunk = []

    for section in sections:
        section_text = "\n".join(section)
        section_len = len(section_text)

        current_len = len("\n".join(current_chunk))

        if current_len + section_len <= max_chunk_size:
            current_chunk.extend(section)
        else:
            if current_chunk:
                chunks.append("\n".join(current_chunk))
            current_chunk = section

    if current_chunk:
        chunks.append("\n".join(current_chunk))

    return chunks
