from abc import ABC, abstractmethod
import hashlib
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


class GCPProxyDocumentStorage(DocumentStorage):
    """Uploads private verification documents to Google Cloud Storage via keyless cross-cloud ingress."""

    def __init__(self, upload_url: str, webhook_secret: str):
        self._upload_url = upload_url
        self._webhook_secret = webhook_secret

    def upload_document(self, object_path: str, content: bytes, content_type: str, metadata: dict[str, str]) -> str:
        import httpx

        response = httpx.post(
            self._upload_url,
            content=content,
            headers={
                "Content-Type": content_type,
                "X-Object-Path": object_path,
                "X-Webhook-Secret": self._webhook_secret,
            },
            timeout=30.0,
        )
        response.raise_for_status()
        return response.json().get("uri", object_path)


_storage_instance: Optional[DocumentStorage] = None


def get_document_storage(settings: Settings) -> DocumentStorage:
    global _storage_instance
    if _storage_instance is None:
        if settings.app_env == "cloud" and settings.gcp_upload_url:
            _storage_instance = GCPProxyDocumentStorage(
                upload_url=settings.gcp_upload_url,
                webhook_secret=settings.webhook_secret,
            )
        else:
            _storage_instance = LocalDiskStorage(settings.local_storage_dir)
    return _storage_instance


def reset_storage_cache() -> None:
    global _storage_instance
    _storage_instance = None
