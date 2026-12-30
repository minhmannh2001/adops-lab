from datetime import datetime, timedelta, timezone

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from adops_api.app import register_data_age
from tests.conftest import D1, row


def data_age(ch) -> list[float]:
    reader = InMemoryMetricReader()
    register_data_age(MeterProvider(metric_readers=[reader]).get_meter("test"), *ch)
    metrics = reader.get_metrics_data()
    if metrics is None:
        return []
    return [p.value for rm in metrics.resource_metrics for sm in rm.scope_metrics for m in sm.metrics
            if m.name == "adops.data.age" for p in m.data.data_points]


def test_data_age_is_the_time_since_the_newest_load(ch, add_rows):
    now = datetime.now(timezone.utc)
    add_rows(row("G1", D1, 100, 1, loaded_at=now - timedelta(hours=5)),
             row("G2", D1, 100, 1, loaded_at=now - timedelta(hours=2)))   # newest load: 2 h ago

    [age] = data_age(ch)

    assert abs(age - 2 * 3600) < 60


def test_no_data_means_no_data_age_point(ch):
    assert data_age(ch) == []
