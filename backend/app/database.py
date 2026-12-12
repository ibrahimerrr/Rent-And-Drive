from abc import ABC, abstractmethod
from datetime import date
import json
from pathlib import Path
import sqlite3
from typing import Optional

from .config import Settings
from .models import Booking, BookingStatus, Car

CARS_CATALOG: list[Car] = [
    Car(
        id="car-egea-sedan",
        name="Fiat Egea 1.4 Fire",
        category="Economy Sedan",
        transmission="Manual",
        seats=5,
        daily_price_usd=35.0,
        fuel="Gasoline",
        image_emoji="🚗",
        accent_color="#2563eb",
    ),
    Car(
        id="car-clio-hatch",
        name="Renault Clio Techno",
        category="Compact Hatchback",
        transmission="Automatic",
        seats=5,
        daily_price_usd=42.0,
        fuel="Hybrid",
        image_emoji="🚙",
        accent_color="#059669",
    ),
    Car(
        id="car-corolla-hybrid",
        name="Toyota Corolla Hybrid",
        category="Midsize Sedan",
        transmission="Automatic",
        seats=5,
        daily_price_usd=58.0,
        fuel="Hybrid",
        image_emoji="🚘",
        accent_color="#7c3aed",
    ),
    Car(
        id="car-togg-t10x",
        name="Togg T10X V2 Long Range",
        category="Electric SUV",
        transmission="Automatic",
        seats=5,
        daily_price_usd=85.0,
        fuel="Electric",
        image_emoji="⚡",
        accent_color="#0891b2",
    ),
    Car(
        id="car-tesla-model3",
        name="Tesla Model 3 Highland",
        category="Premium Electric",
        transmission="Automatic",
        seats=5,
        daily_price_usd=95.0,
        fuel="Electric",
        image_emoji="🏎️",
        accent_color="#dc2626",
    ),
]

CARS_BY_ID: dict[str, Car] = {car.id: car for car in CARS_CATALOG}


def dates_overlap(start_a: date, end_a: date, start_b: date, end_b: date) -> bool:
    """Return True if two [start, end) date intervals overlap."""
    return start_a < end_b and start_b < end_a


class BookingRepository(ABC):
    @abstractmethod
    def create_booking(self, booking: Booking) -> Booking:
        pass

    @abstractmethod
    def get_booking(self, booking_id: str) -> Optional[Booking]:
        pass

    @abstractmethod
    def update_booking(self, booking: Booking) -> Booking:
        pass

    @abstractmethod
    def list_bookings_by_user(self, user_id: str) -> list[Booking]:
        pass

    @abstractmethod
    def list_active_bookings_for_car(self, car_id: str) -> list[Booking]:
        pass

    @abstractmethod
    def delete_booking(self, booking_id: str) -> bool:
        pass

    def is_car_available(self, car_id: str, start_date: date, end_date: date) -> bool:
        for existing in self.list_active_bookings_for_car(car_id):
            existing_start = date.fromisoformat(existing.start_date)
            existing_end = date.fromisoformat(existing.end_date)
            if dates_overlap(start_date, end_date, existing_start, existing_end):
                return False
        return True


class SQLiteBookingRepository(BookingRepository):
    """Local SQLite persistence for zero-cost offline development and automated tests."""

    def __init__(self, db_path: str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bookings (
                    id TEXT PRIMARY KEY,
                    car_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def create_booking(self, booking: Booking) -> Booking:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO bookings (id, car_id, user_id, status, payload) VALUES (?, ?, ?, ?, ?)",
                (booking.id, booking.car_id, booking.user_id, booking.status.value, booking.model_dump_json()),
            )
            conn.commit()
        return booking

    def get_booking(self, booking_id: str) -> Optional[Booking]:
        with self._connect() as conn:
            row = conn.execute("SELECT payload FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        if not row:
            return None
        return Booking.model_validate_json(row[0])

    def update_booking(self, booking: Booking) -> Booking:
        with self._connect() as conn:
            conn.execute(
                "UPDATE bookings SET status = ?, payload = ? WHERE id = ?",
                (booking.status.value, booking.model_dump_json(), booking.id),
            )
            conn.commit()
        return booking

    def list_bookings_by_user(self, user_id: str) -> list[Booking]:
        with self._connect() as conn:
            rows = conn.execute("SELECT payload FROM bookings WHERE user_id = ?", (user_id,)).fetchall()
        bookings = [Booking.model_validate_json(r[0]) for r in rows]
        return sorted(bookings, key=lambda b: b.created_at, reverse=True)

    def list_active_bookings_for_car(self, car_id: str) -> list[Booking]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload FROM bookings WHERE car_id = ? AND status != ?",
                (car_id, BookingStatus.CANCELLED.value),
            ).fetchall()
        return [Booking.model_validate_json(r[0]) for r in rows]

    def delete_booking(self, booking_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))
            conn.commit()
            return cursor.rowcount > 0


class CosmosBookingRepository(BookingRepository):
    """Azure Cosmos DB (NoSQL API) repository used in cloud deployment."""

    def __init__(self, endpoint: str, key: str, database_name: str, container_name: str):
        from azure.cosmos import CosmosClient, exceptions

        self._exceptions = exceptions
        self._client = CosmosClient(endpoint, credential=key)
        self._database = self._client.get_database_client(database_name)
        self._container = self._database.get_container_client(container_name)

    def create_booking(self, booking: Booking) -> Booking:
        self._container.create_item(body=json.loads(booking.model_dump_json()))
        return booking

    def get_booking(self, booking_id: str) -> Optional[Booking]:
        try:
            item = self._container.read_item(item=booking_id, partition_key=booking_id)
            return Booking.model_validate(item)
        except self._exceptions.CosmosResourceNotFoundError:
            return None

    def update_booking(self, booking: Booking) -> Booking:
        self._container.upsert_item(body=json.loads(booking.model_dump_json()))
        return booking

    def list_bookings_by_user(self, user_id: str) -> list[Booking]:
        query = "SELECT * FROM c WHERE c.user_id = @user_id"
        items = list(
            self._container.query_items(
                query=query,
                parameters=[{"name": "@user_id", "value": user_id}],
                enable_cross_partition_query=True,
            )
        )
        bookings = [Booking.model_validate(item) for item in items]
        return sorted(bookings, key=lambda b: b.created_at, reverse=True)

    def list_active_bookings_for_car(self, car_id: str) -> list[Booking]:
        query = "SELECT * FROM c WHERE c.car_id = @car_id AND c.status != @cancelled"
        items = list(
            self._container.query_items(
                query=query,
                parameters=[
                    {"name": "@car_id", "value": car_id},
                    {"name": "@cancelled", "value": BookingStatus.CANCELLED.value},
                ],
                enable_cross_partition_query=True,
            )
        )
        return [Booking.model_validate(item) for item in items]

    def delete_booking(self, booking_id: str) -> bool:
        try:
            self._container.delete_item(item=booking_id, partition_key=booking_id)
            return True
        except self._exceptions.CosmosResourceNotFoundError:
            return False


_repo_instance: Optional[BookingRepository] = None


def get_booking_repository(settings: Settings) -> BookingRepository:
    global _repo_instance
    if _repo_instance is None:
        if settings.app_env == "cloud" and settings.cosmos_endpoint and settings.cosmos_key:
            _repo_instance = CosmosBookingRepository(
                endpoint=settings.cosmos_endpoint,
                key=settings.cosmos_key,
                database_name=settings.cosmos_database_name,
                container_name=settings.cosmos_container_name,
            )
        else:
            _repo_instance = SQLiteBookingRepository(settings.local_db_path)
    return _repo_instance


def reset_repository_cache() -> None:
    """Used by unit tests to inject isolated temporary databases."""
    global _repo_instance
    _repo_instance = None
