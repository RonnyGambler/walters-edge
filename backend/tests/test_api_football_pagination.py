import datetime as dt

import pytest

from app.ingest.api_football import ApiFootball
from app.ingest.base import SourceError


def client_with_page(paging):
    client = ApiFootball.__new__(ApiFootball)
    client._get_page = lambda *_args, **_kwargs: {
        "paging": paging,
        "response": [],
    }
    return client


@pytest.mark.parametrize(
    ("start_page", "expected_total_pages", "season"),
    [
        (True, None, 2025),
        (1, True, 2025),
        (1, None, True),
    ],
)
def test_fixture_pagination_rejects_boolean_numeric_inputs(
    start_page, expected_total_pages, season
):
    client = client_with_page({"current": 1, "total": 1})
    with pytest.raises(ValueError):
        list(
            client.iter_fixture_pages(
                "epl",
                dt.date(2025, 8, 1),
                dt.date(2026, 5, 31),
                season=season,
                start_page=start_page,
                expected_total_pages=expected_total_pages,
            )
        )


@pytest.mark.parametrize(
    "paging",
    [
        {"current": True, "total": 1},
        {"current": 1, "total": True},
    ],
)
def test_fixture_pagination_rejects_boolean_provider_page_metadata(paging):
    client = client_with_page(paging)
    with pytest.raises(SourceError, match="paginación ausente o inválida"):
        list(
            client.iter_fixture_pages(
                "epl",
                dt.date(2025, 8, 1),
                dt.date(2026, 5, 31),
                season=2025,
            )
        )


def test_fixture_pagination_rejects_datetime_instead_of_calendar_date():
    client = client_with_page({"current": 1, "total": 1})
    with pytest.raises(ValueError, match="calendar dates"):
        list(
            client.iter_fixture_pages(
                "epl",
                dt.datetime(2025, 8, 1, tzinfo=dt.timezone.utc),
                dt.date(2026, 5, 31),
                season=2025,
            )
        )
