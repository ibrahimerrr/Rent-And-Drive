from abc import ABC, abstractmethod
import hashlib
import json
from pathlib import Path
import re
from typing import Optional

from .config import Settings


def sanitize_filename(filename: str) -> str:
    base = Path(filename or "upload.bin").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return cleaned[:80] or "upload.bin"


def inspect_document_bytes(data: bytes) -> dict:
    """Pure-Python image/PDF inspection shared by local mode and GCP Cloud Run Function."""
    sha256 = hashlib.sha256(data).hexdigest()
    size = len(data)
    detected_format = "UNKNOWN"
    dimensions: Optional[str] = None

    if data.startswith(b"\x89PNG\r\n\x1a\n") and size >= 24:
        detected_format = "PNG"
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        dimensions = f"{width}x{height}"
    elif data.startswith(b"\xff\xd8\xff"):
        detected_format = "JPEG"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        detected_format = "WEBP"
    elif data.startswith(b"%PDF-"):
        detected_format = "PDF"

    is_valid = detected_format in {"PNG", "JPEG", "WEBP", "PDF"} and size > 0
    note = (
        f"Valid {detected_format} document ({size} bytes)"
        if is_valid
        else f"Unsupported or empty file format ({detected_format})"
    )
    return {
        "file_size_bytes": size,
        "sha256": sha256,
        "detected_format": detected_format,
        "dimensions": dimensions,
        "verified": is_valid,
        "verification_note": note,
    }


class DocumentStorage(ABC):
    @abstractmethod
    def upload_document(self, object_path: str, content: bytes, content_type: str, metadata: dict[str, str]) -> str:
        pass


class LocalDiskStorage(DocumentStorage):
    """Stores uploaded verification files locally during offline development."""

    def __init__(self, base_dir: str):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def upload_document(self, object_path: str, content: bytes, content_type: str, metadata: dict[str, str]) -> str:
        target = self.base_dir / object_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return str(target)


class GCSDocumentStorage(DocumentStorage):
    """Uploads private verification documents to Google Cloud Storage (multi-cloud Azure -> GCP)."""

    def __init__(self, bucket_name: str, sa_key_json: str):
        from google.cloud import storage
        from google.oauth2 import service_account

        if sa_key_json:
            info = json.loads(sa_key_json)
            creds = service_account.Credentials.from_service_account_info(info)
            self._client = storage.Client(credentials=creds, project=info.get("project_id"))
        else:
            self._client = storage.Client()

        self._bucket = self._client.bucket(bucket_name)

    def upload_document(self, object_path: str, content: bytes, content_type: str, metadata: dict[str, str]) -> str:
        blob = self._bucket.blob(object_path)
        blob.metadata = metadata
        blob.upload_from_string(content, content_type=content_type)
        return f"gs://{self._bucket.name}/{object_path}"


_storage_instance: Optional[DocumentStorage] = None


def get_document_storage(settings: Settings) -> DocumentStorage:
    global _storage_instance
    if _storage_instance is None:
        if settings.app_env == "cloud" and settings.gcs_bucket_name:
            _storage_instance = GCSDocumentStorage(
                bucket_name=settings.gcs_bucket_name,
                sa_key_json=settings.gcp_sa_key_json,
            )
        else:
            _storage_instance = LocalDiskStorage(settings.local_storage_dir)
    return _storage_instance


def reset_storage_cache() -> None:
    global _storage_instance
    _storage_instance = None
