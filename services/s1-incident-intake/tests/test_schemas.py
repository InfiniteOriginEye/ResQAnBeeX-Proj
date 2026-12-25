"""Unit tests for Pydantic v2 IncidentCreate validation rules."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.schemas import ChannelEnum, IncidentCreate, SeverityEnum


def _valid_payload(**overrides):
    base = {
        "source": "erss_112",
        "source_event_id": "EVT-100",
        "channel": "112",
        "incident_type": "flood",
        "severity": "low",
        "title": "Waterlogging near bridge",
        "description": "Road submerged by 0.8m",
        "latitude": 11.528,
        "longitude": 76.1685,
        "occurred_at": (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),
    }
    base.update(overrides)
    return base


def test_valid_incident_create_all_spec_channels():
    for channel in [
        "112",
        "181",
        "1070",
        "1091",
        "railmadad",
        "sachet",
        "iot",
        "social_media",
    ]:
        inc = IncidentCreate(**_valid_payload(channel=channel))
        assert inc.channel == ChannelEnum(channel)
        assert inc.severity == SeverityEnum.LOW


def test_occurred_at_in_future_rejected():
    future_ts = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()
    with pytest.raises(ValidationError, match="occurred_at cannot be in the future"):
        IncidentCreate(**_valid_payload(occurred_at=future_ts))


@pytest.mark.parametrize("bad_lat", [-90.1, 90.1, -180.0, 120.0])
def test_latitude_out_of_bounds_rejected(bad_lat: float):
    with pytest.raises(ValidationError):
        IncidentCreate(**_valid_payload(latitude=bad_lat))


@pytest.mark.parametrize("bad_lon", [-180.1, 180.1, -200.0, 360.0])
def test_longitude_out_of_bounds_rejected(bad_lon: float):
    with pytest.raises(ValidationError):
        IncidentCreate(**_valid_payload(longitude=bad_lon))


def test_invalid_channel_rejected():
    with pytest.raises(ValidationError):
        IncidentCreate(**_valid_payload(channel="unknown_channel"))


def test_incident_type_normalized():
    inc = IncidentCreate(**_valid_payload(incident_type="  Flash Flood  "))
    assert inc.incident_type == "flash_flood"
