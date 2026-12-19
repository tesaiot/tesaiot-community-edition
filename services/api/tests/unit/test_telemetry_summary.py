import importlib.util
from datetime import datetime, timezone
from pathlib import Path

# loaded by path: importing the api package needs the server environment
_spec = importlib.util.spec_from_file_location(
    "telemetry_summary", Path(__file__).resolve().parents[2] / "api" / "services" / "telemetry_summary.py")
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
summarize = _module.summarize

H1 = datetime(2026, 12, 19, 20, tzinfo=timezone.utc)
H2 = datetime(2026, 12, 19, 21, tzinfo=timezone.utc)


def _transport(forwarded_by, source):
    return {"mqtt-bridge": "mqtt", "https": "https"}.get(forwarded_by, "unknown")


def test_every_figure_comes_from_the_same_rows():
    got = summarize([
        (H1, "a", "mqtt-bridge", "mqtt", 5, 0),
        (H1, "b", "https", None, 3, 0),
        (H2, "a", "mqtt-bridge", "mqtt", 4, 2),
        (H2, "c", None, None, 1, 0),
    ], _transport)
    assert got["total"] == 13
    assert (got["peak_at"], got["peak"]) == (H1, 8)
    assert got["protocol"] == {"mqtt": 9, "https": 3, "ws": 0, "other": 1}
    assert got["devices"] == {"a", "b", "c"}
    assert (got["live"], got["live_devices"]) == (2, {"a"})


def test_no_data_has_no_peak_hour():
    got = summarize([], _transport)
    assert (got["total"], got["peak_at"], got["peak"]) == (0, None, 0)
