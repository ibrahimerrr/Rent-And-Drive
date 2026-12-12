from datetime import date, datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field, model_validator


class BookingStatus(str, Enum):
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class DocumentType(str, Enum):
    DRIVER_LICENSE = "driver_license"
    SELFIE = "selfie"


class DocumentRecord(BaseModel):
    doc_type: DocumentType
    object_path: str
    original_filename: str
    content_type: str
    uploaded_at: str
    verified: bool = False
    verified_at: Optional[str] = None
    file_size_bytes: Optional[int] = None
    sha256: Optional[str] = None
    detected_format: Optional[str] = None
    dimensions: Optional[str] = None
    verification_note: Optional[str] = None


class Car(BaseModel):
    id: str
    name: str
    category: str
    transmission: str
    seats: int
    daily_price_usd: float
    fuel: str
    image_emoji: str
    accent_color: str


class BookingCreate(BaseModel):
    car_id: str = Field(..., min_length=1, max_length=64)
    start_date: date
    end_date: date
    notes: Optional[str] = Field(default="", max_length=300)

    @model_validator(mode="after")
    def validate_dates(self) -> "BookingCreate":
        if self.end_date <= self.start_date:
            raise ValueError("Return date must be after pickup date (minimum 1 day).")
        if (self.end_date - self.start_date).days > 30:
            raise ValueError("Maximum rental duration is 30 days.")
        return self


class Booking(BaseModel):
    id: str
    car_id: str
    car_name: str
    user_id: str
    user_name: str
    user_email: str
    start_date: str
    end_date: str
    days: int
    total_price_usd: float
    notes: str = ""
    status: BookingStatus = BookingStatus.PENDING_VERIFICATION
    created_at: str
    documents: dict[str, DocumentRecord] = Field(default_factory=dict)


class DocumentProcessedWebhook(BaseModel):
    booking_id: str
    doc_type: DocumentType
    object_path: str
    file_size_bytes: int
    sha256: str
    detected_format: str
    dimensions: Optional[str] = None
    verified: bool = True
    verification_note: str = "Verified by GCP Cloud Run Function"
    processed_at: Optional[str] = None


class UserContext(BaseModel):
    user_id: str
    name: str
    email: str
    auth_mode: str = "entra_id"
