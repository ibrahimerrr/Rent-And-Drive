from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import reset_repository_cache
from app.main import create_app
from app.storage import reset_storage_cache

# Minimal valid 1x1 PNG file bytes
VALID_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("WEBHOOK_SECRET", "test-secret-123")
    get_settings.cache_clear()
    reset_repository_cache()
    reset_storage_cache()

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


AUTH_HEADERS = {
    "Authorization": "Bearer local-demo-token",
    "X-Demo-User": "ibrahim@rentanddrive.local",
}


def test_health_and_cars(client: TestClient):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

    cars_res = client.get("/api/cars")
    assert cars_res.status_code == 200
    cars = cars_res.json()
    assert len(cars) >= 4
    assert cars[0]["daily_price_usd"] > 0


def test_unauthorized_booking_rejected(client: TestClient):
    res = client.post(
        "/api/bookings",
        json={"car_id": "car-egea-sedan", "start_date": "2026-12-20", "end_date": "2026-12-23"},
    )
    assert res.status_code == 401


def test_booking_availability_and_overlap_prevention(client: TestClient):
    # Check availability before booking
    avail = client.get(
        "/api/cars/car-egea-sedan/availability",
        params={"start_date": "2026-12-20", "end_date": "2026-12-23"},
    )
    assert avail.status_code == 200
    assert avail.json()["available"] is True
    assert avail.json()["days"] == 3

    # Create 3-day booking
    created = client.post(
        "/api/bookings",
        headers=AUTH_HEADERS,
        json={
            "car_id": "car-egea-sedan",
            "start_date": "2026-12-20",
            "end_date": "2026-12-23",
            "notes": "Airport pickup",
        },
    )
    assert created.status_code == 201
    booking = created.json()
    assert booking["days"] == 3
    assert booking["status"] == "PENDING_VERIFICATION"

    # Overlapping dates must fail with 409 Conflict
    conflict = client.post(
        "/api/bookings",
        headers=AUTH_HEADERS,
        json={"car_id": "car-egea-sedan", "start_date": "2026-12-22", "end_date": "2026-12-25"},
    )
    assert conflict.status_code == 409


def test_webhook_confirms_booking_after_license_and_selfie(client: TestClient):
    created = client.post(
        "/api/bookings",
        headers=AUTH_HEADERS,
        json={"car_id": "car-clio-hatch", "start_date": "2026-12-25", "end_date": "2026-12-28"},
    )
    assert created.status_code == 201
    booking_id = created.json()["id"]

    # Reject bad webhook secret
    bad_wh = client.post(
        "/api/webhooks/document-processed",
        headers={"X-Webhook-Secret": "wrong-secret"},
        json={
            "booking_id": booking_id,
            "doc_type": "driver_license",
            "object_path": f"bookings/{booking_id}/driver_license_1.png",
            "file_size_bytes": len(VALID_PNG_BYTES),
            "sha256": "abc123",
            "detected_format": "PNG",
            "verified": True,
        },
    )
    assert bad_wh.status_code == 401

    # 1. Verify driver_license -> still PENDING_VERIFICATION (needs selfie too)
    wh1 = client.post(
        "/api/webhooks/document-processed",
        headers={"X-Webhook-Secret": "test-secret-123"},
        json={
            "booking_id": booking_id,
            "doc_type": "driver_license",
            "object_path": f"bookings/{booking_id}/driver_license_1.png",
            "file_size_bytes": len(VALID_PNG_BYTES),
            "sha256": "hash-license",
            "detected_format": "PNG",
            "dimensions": "1x1",
            "verified": True,
        },
    )
    assert wh1.status_code == 200
    assert wh1.json()["status"] == "PENDING_VERIFICATION"

    # 2. Verify selfie -> automatically transitions to CONFIRMED!
    wh2 = client.post(
        "/api/webhooks/document-processed",
        headers={"X-Webhook-Secret": "test-secret-123"},
        json={
            "booking_id": booking_id,
            "doc_type": "selfie",
            "object_path": f"bookings/{booking_id}/selfie_1.png",
            "file_size_bytes": len(VALID_PNG_BYTES),
            "sha256": "hash-selfie",
            "detected_format": "PNG",
            "dimensions": "1x1",
            "verified": True,
        },
    )
    assert wh2.status_code == 200
    assert wh2.json()["status"] == "CONFIRMED"
    assert wh2.json()["documents"]["driver_license"]["verified"] is True
    assert wh2.json()["documents"]["selfie"]["verified"] is True
