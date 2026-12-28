from datetime import date

import pytest

from app import app


@pytest.fixture(autouse=True)
def all_conversions_in():
    """Pin "today" long after the test days, or late conversions would depend on the run date."""
    app.state.fake_today = date(2030, 1, 1)
    yield
    app.state.fake_today = None
