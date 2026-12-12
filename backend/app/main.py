from datetime import date, datetime, timezone
import hmac
import time
import uuid
from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware

from .auth import get_current_user
from .config import Settings, get_settings
from .database import CARS_BY_ID, CARS_CATALOG, get_booking_repository
from .models import (
    Booking,
    BookingCreate,
    BookingStatus,
    Car,
    DocumentProcessedWebhook,
    DocumentRecord,
    DocumentType,
    UserContext,
)
from .storage import get_document_storage, inspect_document_bytes, sanitize_filename

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Rent & Drive API",
        description="Multi-cloud car rental booking API (Azure Container Apps + Cosmos DB + GCP Cloud Storage/Functions).",
        version="1.0.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health(cfg: Settings = Depends(get_settings)) -> dict:
        return {
            "status": "ok",
            "service": "rent-and-drive-api",
            "env": cfg.app_env,
            "database": "cosmosdb" if (cfg.app_env == "cloud" and cfg.cosmos_endpoint) else "sqlite",
            "storage": "gcs" if (cfg.app_env == "cloud" and cfg.gcs_bucket_name) else "local_disk",
        }

    @app.get("/api/me", response_model=UserContext)
    def get_me(user: UserContext = Depends(get_current_user)) -> UserContext:
        return user

    @app.get("/api/cars", response_model=list[Car])
    def list_cars() -> list[Car]:
        return CARS_CATALOG

    @app.get("/api/cars/{car_id}/availability")
    def check_availability(
        car_id: str,
        start_date: date = Query(...),
        end_date: date = Query(...),
        cfg: Settings = Depends(get_settings),
    ) -> dict:
        car = CARS_BY_ID.get(car_id)
        if not car:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Car not found.")
        if end_date <= start_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Return date must be after pickup date.",
            )
        repo = get_booking_repository(cfg)
        available = repo.is_car_available(car_id, start_date, end_date)
        days = (end_date - start_date).days
        return {
            "car_id": car_id,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "days": days,
            "total_price_usd": round(days * car.daily_price_usd, 2),
            "available": available,
        }

    @app.get("/api/bookings", response_model=list[Booking])
    def list_my_bookings(
        user: UserContext = Depends(get_current_user),
        cfg: Settings = Depends(get_settings),
    ) -> list[Booking]:
        repo = get_booking_repository(cfg)
        return repo.list_bookings_by_user(user.user_id)

    @app.post("/api/bookings", response_model=Booking, status_code=status.HTTP_201_CREATED)
    def create_booking(
        payload: BookingCreate,
        user: UserContext = Depends(get_current_user),
        cfg: Settings = Depends(get_settings),
    ) -> Booking:
        car = CARS_BY_ID.get(payload.car_id)
        if not car:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected car does not exist.")

        repo = get_booking_repository(cfg)
        if not repo.is_car_available(payload.car_id, payload.start_date, payload.end_date):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"{car.name} is already booked for the selected dates. Please choose different dates or another car.",
            )

        days = (payload.end_date - payload.start_date).days
        booking = Booking(
            id=f"bk-{uuid.uuid4().hex[:10]}",
            car_id=car.id,
            car_name=car.name,
            user_id=user.user_id,
            user_name=user.name,
            user_email=user.email,
            start_date=payload.start_date.isoformat(),
            end_date=payload.end_date.isoformat(),
            days=days,
            total_price_usd=round(days * car.daily_price_usd, 2),
            notes=(payload.notes or "").strip(),
            status=BookingStatus.PENDING_VERIFICATION,
            created_at=datetime.now(timezone.utc).isoformat(),
            documents={},
        )
        return repo.create_booking(booking)

    @app.get("/api/bookings/{booking_id}", response_model=Booking)
    def get_booking(
        booking_id: str,
        user: UserContext = Depends(get_current_user),
        cfg: Settings = Depends(get_settings),
    ) -> Booking:
        repo = get_booking_repository(cfg)
        booking = repo.get_booking(booking_id)
        if not booking or booking.user_id != user.user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found.")
        return booking

    @app.delete("/api/bookings/{booking_id}", status_code=status.HTTP_204_NO_CONTENT)
    def cancel_booking(
        booking_id: str,
        user: UserContext = Depends(get_current_user),
        cfg: Settings = Depends(get_settings),
    ) -> None:
        repo = get_booking_repository(cfg)
        booking = repo.get_booking(booking_id)
        if not booking or booking.user_id != user.user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found.")
        booking.status = BookingStatus.CANCELLED
        repo.update_booking(booking)

    def _apply_document_verification(payload: DocumentProcessedWebhook, cfg: Settings) -> Booking:
        repo = get_booking_repository(cfg)
        booking = repo.get_booking(payload.booking_id)
        if not booking:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found.")

        doc_key = payload.doc_type.value
        existing_doc = booking.documents.get(doc_key)
        now_iso = payload.processed_at or datetime.now(timezone.utc).isoformat()

        if existing_doc:
            existing_doc.verified = payload.verified
            existing_doc.verified_at = now_iso
            existing_doc.file_size_bytes = payload.file_size_bytes
            existing_doc.sha256 = payload.sha256
            existing_doc.detected_format = payload.detected_format
            existing_doc.dimensions = payload.dimensions
            existing_doc.verification_note = payload.verification_note
        else:
            booking.documents[doc_key] = DocumentRecord(
                doc_type=payload.doc_type,
                object_path=payload.object_path,
                original_filename=payload.object_path.split("/")[-1],
                content_type="application/octet-stream",
                uploaded_at=now_iso,
                verified=payload.verified,
                verified_at=now_iso,
                file_size_bytes=payload.file_size_bytes,
                sha256=payload.sha256,
                detected_format=payload.detected_format,
                dimensions=payload.dimensions,
                verification_note=payload.verification_note,
            )

        # Confirm booking automatically once both driver's license and selfie are verified
        license_doc = booking.documents.get(DocumentType.DRIVER_LICENSE.value)
        selfie_doc = booking.documents.get(DocumentType.SELFIE.value)
        if (
            booking.status != BookingStatus.CANCELLED
            and license_doc
            and license_doc.verified
            and selfie_doc
            and selfie_doc.verified
        ):
            booking.status = BookingStatus.CONFIRMED

        return repo.update_booking(booking)

    def _simulate_local_event_function(
        booking_id: str,
        doc_type: DocumentType,
        object_path: str,
        content: bytes,
        cfg: Settings,
    ) -> None:
        """Local dev simulator mimicking the asynchronous GCP Cloud Run Function event trigger."""
        time.sleep(1.0)
        result = inspect_document_bytes(content)
        webhook_payload = DocumentProcessedWebhook(
            booking_id=booking_id,
            doc_type=doc_type,
            object_path=object_path,
            file_size_bytes=result["file_size_bytes"],
            sha256=result["sha256"],
            detected_format=result["detected_format"],
            dimensions=result["dimensions"],
            verified=result["verified"],
            verification_note=f"[Local Simulator] {result['verification_note']}",
            processed_at=datetime.now(timezone.utc).isoformat(),
        )
        _apply_document_verification(webhook_payload, cfg)

    @app.post("/api/bookings/{booking_id}/documents/{doc_type}", response_model=Booking)
    async def upload_booking_document(
        booking_id: str,
        doc_type: DocumentType,
        background_tasks: BackgroundTasks,
        file: UploadFile = File(...),
        user: UserContext = Depends(get_current_user),
        cfg: Settings = Depends(get_settings),
    ) -> Booking:
        repo = get_booking_repository(cfg)
        booking = repo.get_booking(booking_id)
        if not booking or booking.user_id != user.user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found.")
        if booking.status == BookingStatus.CANCELLED:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot upload to a cancelled booking.")

        content_type = file.content_type or "application/octet-stream"
        if content_type not in ALLOWED_CONTENT_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only JPEG, PNG, WEBP, or PDF files are accepted.",
            )

        content = await file.read()
        if not content or len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File must be non-empty and smaller than 5 MB.",
            )

        safe_name = sanitize_filename(file.filename or f"{doc_type.value}.jpg")
        object_path = f"bookings/{booking_id}/{doc_type.value}_{uuid.uuid4().hex[:6]}_{safe_name}"

        storage = get_document_storage(cfg)
        storage.upload_document(
            object_path=object_path,
            content=content,
            content_type=content_type,
            metadata={
                "booking_id": booking_id,
                "doc_type": doc_type.value,
                "user_id": user.user_id,
            },
        )

        booking.documents[doc_type.value] = DocumentRecord(
            doc_type=doc_type,
            object_path=object_path,
            original_filename=safe_name,
            content_type=content_type,
            uploaded_at=datetime.now(timezone.utc).isoformat(),
            verified=False,
            file_size_bytes=len(content),
            verification_note="Uploaded to private storage; awaiting serverless verification...",
        )
        updated = repo.update_booking(booking)

        # In cloud mode, the real GCP Cloud Run Function triggers from GCS object.finalized!
        # In local mode, simulate that event asynchronously so offline dev matches production.
        if cfg.app_env == "local":
            background_tasks.add_task(_simulate_local_event_function, booking_id, doc_type, object_path, content, cfg)

        return updated

    @app.post("/api/webhooks/document-processed", response_model=Booking)
    def document_processed_webhook(
        payload: DocumentProcessedWebhook,
        x_webhook_secret: str = Header(default=""),
        cfg: Settings = Depends(get_settings),
    ) -> Booking:
        """Cross-cloud webhook called by GCP Cloud Run Function after verifying an uploaded file."""
        if not cfg.webhook_secret or not hmac.compare_digest(x_webhook_secret, cfg.webhook_secret):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook secret.")
        return _apply_document_verification(payload, cfg)

    return app


app = create_app()
