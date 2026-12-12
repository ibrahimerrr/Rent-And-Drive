from datetime import datetime, timezone
import hmac
import logging
import os
import functions_framework
from google.cloud import storage
import httpx

from processor import inspect_document_bytes, parse_object_path

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@functions_framework.http
def upload_document(request):
    """Authenticated ingress helper allowing Azure Backend to write to the private GCS bucket
    without requiring static GCP Service Account JSON keys (respects iam.disableServiceAccountKeyCreation).
    Writing to the bucket then triggers verify_uploaded_document via Eventarc object.finalized.
    """
    if request.method != "POST":
        return ("Method Not Allowed", 405)

    expected_secret = os.environ.get("WEBHOOK_SECRET", "")
    provided_secret = request.headers.get("X-Webhook-Secret", "")
    if not expected_secret or not hmac.compare_digest(provided_secret, expected_secret):
        return ("Unauthorized", 401)

    object_path = request.headers.get("X-Object-Path", "").lstrip("/")
    booking_id, doc_type = parse_object_path(object_path)
    if not booking_id or not doc_type:
        return ("Invalid X-Object-Path", 400)

    bucket_name = os.environ.get("DOCUMENTS_BUCKET", "")
    if not bucket_name:
        return ("Server misconfigured", 500)

    content = request.get_data()
    if not content:
        return ("Empty payload", 400)

    content_type = request.headers.get("Content-Type", "application/octet-stream")
    client = storage.Client()
    blob = client.bucket(bucket_name).blob(object_path)
    blob.upload_from_string(content, content_type=content_type)

    logger.info("Stored gs://%s/%s (%d bytes)", bucket_name, object_path, len(content))
    return ({"status": "stored", "uri": f"gs://{bucket_name}/{object_path}"}, 201)


@functions_framework.cloud_event
def verify_uploaded_document(cloud_event) -> None:
    """Event-triggered GCP Cloud Run Function (2nd Gen).

    Triggered automatically by Eventarc when a file is finalized in the private GCS bucket
    (event type: google.cloud.storage.object.v1.finalized).
    Downloads the uploaded driver's license or selfie, validates its integrity, and calls
    the Azure Container Apps backend webhook using a secret from Google Secret Manager.
    """
    data = cloud_event.data or {}
    bucket_name = data.get("bucket")
    object_name = data.get("name", "")

    if not bucket_name or not object_name:
        logger.warning("Ignoring malformed Cloud Storage event: %s", data)
        return

    booking_id, doc_type = parse_object_path(object_name)
    if not booking_id or not doc_type:
        logger.info("Skipping non-booking object: gs://%s/%s", bucket_name, object_name)
        return

    logger.info("Processing %s for booking %s from gs://%s/%s", doc_type, booking_id, bucket_name, object_name)

    # Download bytes from private GCS bucket using the function's service account identity
    client = storage.Client()
    blob = client.bucket(bucket_name).blob(object_name)
    file_bytes = blob.download_as_bytes()

    inspection = inspect_document_bytes(file_bytes)

    azure_backend_url = os.environ.get("AZURE_BACKEND_URL", "").rstrip("/")
    webhook_secret = os.environ.get("WEBHOOK_SECRET", "")

    if not azure_backend_url or not webhook_secret:
        raise RuntimeError("AZURE_BACKEND_URL and WEBHOOK_SECRET (from Secret Manager) must be configured.")

    payload = {
        "booking_id": booking_id,
        "doc_type": doc_type,
        "object_path": object_name,
        "file_size_bytes": inspection["file_size_bytes"],
        "sha256": inspection["sha256"],
        "detected_format": inspection["detected_format"],
        "dimensions": inspection["dimensions"],
        "verified": inspection["verified"],
        "verification_note": inspection["verification_note"],
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }

    webhook_url = f"{azure_backend_url}/api/webhooks/document-processed"
    response = httpx.post(
        webhook_url,
        json=payload,
        headers={"X-Webhook-Secret": webhook_secret},
        timeout=15.0,
    )
    response.raise_for_status()
    logger.info(
        "Successfully notified Azure backend for booking %s (%s) -> HTTP %s",
        booking_id,
        doc_type,
        response.status_code,
    )
