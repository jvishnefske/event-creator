"""Helpers for uploaded event pictures.

Uploads are checked by extension and by their leading magic bytes and stored
as-is under a sanitised name; nothing parses the image data.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from flask import current_app
from werkzeug.utils import secure_filename

UPLOAD_DIR_ENV = "EVENT_CREATOR_UPLOAD_DIR"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"
MAGIC_BY_EXTENSION = {".png": PNG_MAGIC, ".jpg": JPEG_MAGIC, ".jpeg": JPEG_MAGIC}
_UNSAFE = re.compile(r"""[:/?#\[\]@!$&'()*+,;=% ]""")


def fix_filename(filename: str) -> str:
    """Replace URL-reserved characters with underscores."""
    return _UNSAFE.sub("_", filename)


def upload_dir() -> Path:
    """Directory for uploaded pictures (writable volume in containers)."""
    configured = os.environ.get(UPLOAD_DIR_ENV)
    if configured:
        return Path(configured)
    return Path(current_app.root_path) / "static" / "event_images"


def stored_name(filename: str) -> str:
    """The name an upload is stored under (sanitised); ValueError if unusable."""
    name = secure_filename(fix_filename(filename or ""))
    stem, ext = os.path.splitext(name)
    ext = ext.lower()
    if ext not in MAGIC_BY_EXTENSION:
        raise ValueError(f"unsupported picture type {ext or '(none)'}")
    return f"{stem}{ext}"


def check_picture_content(head: bytes, name: str) -> None:
    """Raise ValueError unless ``head`` starts like a picture of ``name``'s type."""
    magic = MAGIC_BY_EXTENSION[os.path.splitext(name)[1]]
    if not head.startswith(magic):
        raise ValueError("the file's content does not match its picture type")


def save_picture(form_picture) -> str | bool:
    """Save an uploaded picture; returns its stored name, or False if none."""
    if not form_picture:
        return False
    picture_fn = stored_name(form_picture.filename)
    stream = form_picture.stream
    head = stream.read(len(PNG_MAGIC))
    stream.seek(0)
    check_picture_content(head, picture_fn)
    folder = upload_dir()
    folder.mkdir(parents=True, exist_ok=True)
    form_picture.save(folder / picture_fn)
    return picture_fn
