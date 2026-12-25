"""File storage: local disk for development, any S3-compatible service otherwise."""
import re
import uuid
from pathlib import Path
from typing import Protocol

from app.core.config import settings
from app.core.errors import Invalid, NotFound

# What we accept, and how each kind of file must begin. Text formats have no signature.
SIGNATURES: dict[str, tuple[tuple[str, ...], tuple[bytes, ...]]] = {
    "image/png": ((".png",), (b"\x89PNG\r\n\x1a\n",)), "image/jpeg": ((".jpg", ".jpeg"), (b"\xff\xd8\xff",)),
    "image/gif": ((".gif",), (b"GIF87a", b"GIF89a")), "image/webp": ((".webp",), (b"RIFF",)),
    "application/pdf": ((".pdf",), (b"%PDF-",)),
    "application/zip": ((".zip",), (b"PK\x03\x04",)),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ((".docx",), (b"PK\x03\x04",)),
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ((".xlsx",), (b"PK\x03\x04",)),
    "text/plain": ((".txt", ".log"), ()), "text/csv": ((".csv",), ()),
}


def clean_name(name: str | None) -> str:
    base = re.sub(r"[^\w.\- ()]+", "_", (name or "file").replace("\\", "/").rsplit("/", 1)[-1]).strip(". ")
    return base[-200:] or "file"


def inspect(name: str, data: bytes) -> str:
    """The file type, decided from the extension and the first bytes. The browser's claim is ignored."""
    if not data:
        raise Invalid("This file is empty.")
    if len(data) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise Invalid(f"Files can be up to {settings.MAX_UPLOAD_MB} MB.")
    ext = Path(name).suffix.lower()
    for mime, (exts, magic) in SIGNATURES.items():
        if ext in exts:
            if magic and not data.startswith(magic):
                raise Invalid(f"This does not look like a real {ext} file.")
            if not magic and b"\x00" in data[:4096]:
                raise Invalid(f"This does not look like a real {ext} file.")
            return mime
    raise Invalid("This file type is not allowed. Use an image, PDF, Office document, ZIP, CSV or text file.")


class Storage(Protocol):
    def put(self, key: str, data: bytes, mime: str) -> None: ...
    def get(self, key: str) -> bytes: ...


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not p.is_relative_to(self.root):
            raise NotFound("File not found.")
        return p

    def put(self, key: str, data: bytes, mime: str) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError:
            raise NotFound("File not found.") from None


class S3Storage:
    def __init__(self):
        import boto3
        self.s3 = boto3.client("s3", endpoint_url=settings.S3_ENDPOINT or None, aws_access_key_id=settings.S3_ACCESS_KEY,
                               aws_secret_access_key=settings.S3_SECRET_KEY)

    def put(self, key: str, data: bytes, mime: str) -> None:
        self.s3.put_object(Bucket=settings.S3_BUCKET, Key=key, Body=data, ContentType=mime)

    def get(self, key: str) -> bytes:
        try:
            return self.s3.get_object(Bucket=settings.S3_BUCKET, Key=key)["Body"].read()
        except self.s3.exceptions.NoSuchKey:
            raise NotFound("File not found.") from None


_storage: Storage | None = None


def storage() -> Storage:
    global _storage
    if _storage is None:
        _storage = S3Storage() if settings.STORAGE_PROVIDER == "s3" else LocalStorage(settings.STORAGE_LOCAL_PATH)
    return _storage


def new_key(org: uuid.UUID, ticket: uuid.UUID) -> str:
    return f"{org}/{ticket}/{uuid.uuid4()}"
