from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from deals.cli import parse_nights, parse_window
from deals.config import Secrets, load_config
from deals.http import cache_key
from deals.models import Itinerary, Segment


def test_load_config_reads_toml(tmp_path: Path):
    p = tmp_path / "config.toml"
    p.write_text('[origins]\notp_min_saving_eur = "55"\n', encoding="utf-8")
    cfg = load_config(p)
    assert cfg.origins.otp_min_saving_eur == Decimal("55")
    assert cfg.origins.primary == ["IAS"]


def test_load_config_missing_file_gives_defaults(tmp_path: Path):
    assert load_config(tmp_path / "nope.toml").display_tz == "Europe/Bucharest"


def test_repo_config_toml_is_valid():
    cfg = load_config(Path(__file__).parents[1] / "config.toml")
    assert cfg.origins.ground_cost_ias_otp_eur == Decimal("25")


def test_secrets_are_hidden_in_repr(monkeypatch):
    monkeypatch.setenv("TRAVELPAYOUTS_TOKEN", "abc123")
    s = Secrets(_env_file=None)
    assert "abc123" not in repr(s)
    assert s.travelpayouts_token.get_secret_value() == "abc123"


def test_cache_key_ignores_secret_params():
    assert cache_key("u", {"a": 1, "token": "x"}) == cache_key("u", {"a": 1, "token": "y"})
    assert cache_key("u", {"a": 1}) != cache_key("u", {"a": 2})


def _itinerary(**kw) -> Itinerary:
    dep = datetime(2027, 3, 5, 6, 10, tzinfo=timezone(timedelta(hours=2)))
    base = dict(
        provider="p",
        origin="IAS",
        destination="BCN",
        departure_at=dep,
        return_at=dep + timedelta(days=4),
        outbound=[
            Segment(
                origin="IAS",
                destination="BCN",
                departure_at=dep,
                carrier="W6",
                flight_number="3305",
            )
        ],
        price_total_eur=Decimal("100"),
        deep_link="https://example.test",
    )
    return Itinerary(**(base | kw))


def test_itinerary_normalises_to_utc():
    assert _itinerary().departure_at.tzinfo == UTC
    assert _itinerary().departure_at.hour == 4


def test_naive_datetime_rejected():
    with pytest.raises(ValidationError):
        _itinerary(departure_at=datetime(2027, 3, 5, 6, 10))


def test_dedupe_key_uses_flights_and_dates():
    assert _itinerary().dedupe_key == "W63305|2027-03-05|2027-03-09"
    assert _itinerary(outbound=[]).dedupe_key == "IAS-BCN|2027-03-05|2027-03-09"


def test_parse_window_and_nights():
    assert parse_window("2027-02") == (date(2027, 2, 1), date(2027, 2, 28))
    assert parse_window("2027-03-01..2027-04-15") == (date(2027, 3, 1), date(2027, 4, 15))
    assert parse_window("2027-03-05") == (date(2027, 3, 5), date(2027, 3, 5))
    assert parse_nights("3-6") == (3, 6)
    assert parse_nights(None) == (None, None)
