import io
import json
import logging

from opentelemetry import trace

from adops_ingest.telemetry import setup_telemetry


def test_log_lines_are_json_and_carry_the_current_trace_id():
    out = io.StringIO()
    setup_telemetry("test", otlp_endpoint=None, log_stream=out)

    with trace.get_tracer("test").start_as_current_span("work") as span:
        logging.getLogger("adops").info("fetched page", extra={"rows": 18})

    line = json.loads(out.getvalue().strip().splitlines()[-1])
    assert line["msg"] == "fetched page"
    assert line["rows"] == 18
    assert line["trace_id"] == format(span.get_span_context().trace_id, "032x")
