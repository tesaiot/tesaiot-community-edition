"""The health score is what answered, over what could be checked."""
import importlib.util
import time
from pathlib import Path

_PATH = Path(__file__).resolve().parents[2] / 'api' / 'services' / 'service_probe.py'
_SPEC = importlib.util.spec_from_file_location('service_probe', _PATH)
service_probe = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(service_probe)


def _refused():
    raise ConnectionRefusedError


def test_a_service_that_does_not_answer_is_down_and_lowers_the_score():
    result = service_probe.probe_services({'redis': lambda: True, 'vault': _refused, 'mongodb': lambda: False})
    assert {name: entry['status'] for name, entry in result.items()} == {
        'redis': 'healthy', 'vault': 'down', 'mongodb': 'down', 'api_gateway': 'healthy'}
    counts = service_probe.health_counts(entry['status'] for entry in result.values())
    assert counts == {'healthy': 2, 'checked': 4, 'score': 50}


def test_a_probe_that_hangs_is_down(monkeypatch):
    monkeypatch.setattr(service_probe, 'PROBE_TIMEOUT', 0.05)
    result = service_probe.probe_services({'mongodb': lambda: time.sleep(1.5) or True})
    assert result['mongodb'] == {'status': 'down', 'response_time_ms': None}


def test_unknown_is_left_out_of_the_score():
    assert service_probe.health_counts(['healthy', 'unknown', 'unknown'])['score'] == 100
    assert service_probe.health_counts(['unknown'])['score'] is None
