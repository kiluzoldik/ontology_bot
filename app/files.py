import os
from pathlib import Path
import uuid

FILE_STORAGE_PATH = Path(os.getenv("FILE_STORAGE_PATH", "./data"))

def ensure_user_dir(user_id):
    p = FILE_STORAGE_PATH / str(user_id)
    p.mkdir(parents=True, exist_ok=True)
    return p

def save_uploaded_file(user_id, filename, bytes_content):
    user_dir = ensure_user_dir(user_id)
    safe_name = f"{uuid.uuid4().hex}_{Path(filename).name}"
    path = user_dir / safe_name
    with open(path, "wb") as f:
        f.write(bytes_content)
    return str(path)

def make_output_filename(user_id, title="filled_tz"):
    user_dir = ensure_user_dir(user_id)
    fname = f"{title}_{uuid.uuid4().hex}.docx"
    return str(user_dir / fname)
