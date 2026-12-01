"""Domain models (pydantic) and persisted tables (SQLModel).

Money is Decimal EUR. Datetimes are timezone-aware UTC.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator
from sqlmodel import Field as SQLField
from sqlmodel import SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


def _require_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("datetime must be timezone-aware")
    return value.astimezone(UTC)


class TripType(StrEnum):
    ONE_WAY = "one_way"
    RETURN = "return"


class SearchQuery(BaseModel):
    origins: list[str] = ["IAS"]
    destination: str | None = None  # IATA airport/city code; None means "anywhere"
    depart_from: date
    depart_to: date
    return_from: date | None = None
    return_to: date | None = None
    trip_type: TripType = TripType.RETURN
    min_nights: int | None = None
    max_nights: int | None = None
    weekdays: list[int] | None = None  # 0=Mon..6=Sun
    adults: int = Field(default=1, ge=1, le=9)
    max_price_eur: Decimal | None = None
    max_stops: int = Field(default=1, ge=0, le=2)
    cabin_bag_required: bool = False

    @field_validator("origins")
    @classmethod
    def _upper_origins(cls, v: list[str]) -> list[str]:
        return [o.upper() for o in v]

    @field_validator("destination")
    @classmethod
    def _upper_destination(cls, v: str | None) -> str | None:
        return v.upper() if v else v


class Segment(BaseModel):
    origin: str
    destination: str
    departure_at: datetime
    arrival_at: datetime | None = None
    carrier: str
    flight_number: str

    _utc_dep = field_validator("departure_at")(_require_utc)

    @field_validator("arrival_at")
    @classmethod
    def _utc_arr(cls, v: datetime | None) -> datetime | None:
        return _require_utc(v) if v else v


class Itinerary(BaseModel):
    provider: str
    origin: str
    destination: str
    departure_at: datetime
    return_at: datetime | None = None
    outbound: list[Segment] = []
    inbound: list[Segment] = []
    stops_out: int = 0
    stops_back: int | None = None
    duration_min: int | None = None
    adults: int = 1
    price_total_eur: Decimal  # total for all passengers
    source_currency: str = "EUR"
    fx_rate_to_eur: Decimal = Decimal("1")
    bag_note: str = "bag policy unknown; check the airline"
    self_transfer: bool = False
    deep_link: str
    found_at: datetime | None = None

    _utc_dep = field_validator("departure_at")(_require_utc)

    @field_validator("return_at", "found_at")
    @classmethod
    def _utc_optional(cls, v: datetime | None) -> datetime | None:
        return _require_utc(v) if v else v

    @property
    def price_per_person_eur(self) -> Decimal:
        return (self.price_total_eur / self.adults).quantize(Decimal("0.01"))

    @property
    def dedupe_key(self) -> str:
        """Flight numbers + dates, so the same trip from two providers merges."""
        flights = [f"{s.carrier}{s.flight_number}" for s in self.outbound + self.inbound]
        dep = self.departure_at.date().isoformat()
        ret = self.return_at.date().isoformat() if self.return_at else "-"
        ident = "+".join(flights) or f"{self.origin}-{self.destination}"
        return f"{ident}|{dep}|{ret}"


class Stay(BaseModel):
    provider: str
    name: str
    city: str
    check_in: date
    check_out: date
    price_total_eur: Decimal
    rating_10: Decimal | None = None
    entire_place: bool | None = None
    deep_link: str


# ---- Persisted tables ----


class WatchItem(SQLModel, table=True):
    __tablename__ = "watch_items"

    id: int | None = SQLField(default=None, primary_key=True)
    origins: str = "IAS,OTP"  # comma-separated IATA codes
    destination: str | None = None
    depart_from: date
    depart_to: date
    min_nights: int | None = None
    max_nights: int | None = None
    adults: int = 1
    max_price_eur: Decimal | None = SQLField(default=None, max_digits=10, decimal_places=2)
    created_at: datetime = SQLField(default_factory=utcnow)


class PriceObservation(SQLModel, table=True):
    __tablename__ = "price_observations"

    id: int | None = SQLField(default=None, primary_key=True)
    watch_item_id: int | None = SQLField(default=None, foreign_key="watch_items.id", index=True)
    provider: str
    route: str = SQLField(index=True)  # e.g. "IAS-BCN"
    dedupe_key: str = SQLField(index=True)
    departure_date: date
    return_date: date | None = None
    price_total_eur: Decimal = SQLField(max_digits=10, decimal_places=2)
    adults: int = 1
    source_currency: str = "EUR"
    fx_rate_to_eur: Decimal = SQLField(default=Decimal("1"), max_digits=12, decimal_places=6)
    observed_at: datetime = SQLField(default_factory=utcnow, index=True)


class HttpCacheEntry(SQLModel, table=True):
    __tablename__ = "http_cache"

    key: str = SQLField(primary_key=True)
    body: str
    expires_at: datetime
