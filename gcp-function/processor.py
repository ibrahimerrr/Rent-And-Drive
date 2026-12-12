import hashlib
import re
from typing import Optional

OBJECT_PATH_PATTERN = re.compile(r"^bookings/(?P<booking_id>[^/]+)/(?P<doc_type>driver_license|selfie)_")


def parse_object_path(object_name: str) -> tuple[Optional[str], Optional[str]]:
    """Extract booking_id and doc_type from GCS object path bookings/<booking_id>/<doc_type>_<name>."""
    match = OBJECT_PATH_PATTERN.match(object_name or "")
    if not match:
        return None, None
    return match.group("booking_id"), match.group("doc_type")


def inspect_document_bytes(data: bytes) -> dict:
    """Validate uploaded image/PDF magic bytes, size, dimensions (PNG), and compute SHA-256."""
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
        f"Verified {detected_format} ({size} bytes) by GCP Cloud Run Function"
        if is_valid
        else f"Rejected unsupported/empty file ({detected_format})"
    )

    return {
        "file_size_bytes": size,
        "sha256": sha256,
        "detected_format": detected_format,
        "dimensions": dimensions,
        "verified": is_valid,
        "verification_note": note,
    }
