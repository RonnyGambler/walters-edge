"""Regression coverage for independent scheduled task cadence."""

from app.config import settings
from app.scheduler import celery


def test_soccer_shadow_schedule_has_independent_cadence():
    assert (
        celery.conf.beat_schedule["soc-shadow-2h"]["schedule"]
        == settings.soccer_shadow_interval_hours * 3600
    )
    assert settings.soccer_shadow_interval_hours == 2


def test_soccer_shadow_schedule_interval_must_be_positive():
    import pytest
    from pydantic import ValidationError
    from app.config.settings import Settings

    with pytest.raises(ValidationError):
        Settings(soccer_shadow_interval_hours=0)
