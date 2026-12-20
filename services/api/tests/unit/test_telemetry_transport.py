"""The dashboard's protocol split must recognise the labels the ingest paths really store."""
import importlib.util
import re
from pathlib import Path

_PATH = Path(__file__).resolve().parents[2] / 'api' / 'services' / 'telemetry_transport.py'
_SPEC = importlib.util.spec_from_file_location('telemetry_transport', _PATH)
telemetry_transport = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(telemetry_transport)
transport_of = telemetry_transport.transport_of


def test_bridge_over_tls_is_mqtt():
    assert transport_of(None, 'mqtt_bridge_vault') == 'mqtt'


def test_device_api_is_https():
    assert transport_of('device_api') == 'https'
    assert transport_of(None, None, 'device_api_batch') == 'https'


def test_first_recognised_label_wins():
    assert transport_of(None, 'kitchen sensor', 'api_v1_telemetry') == 'https'


def test_unknown_is_not_guessed():
    assert transport_of(None, None) is None
    assert transport_of('kitchen sensor') is None


WRITERS = [
    'api/api/controllers/device_api.py', 'api/api/controllers/device_api_key.py',
    'api/api/controllers/device_auth.py', 'api/api/controllers/telemetry.py',
    'api/api/services/device_auth_service.py', 'api/api/services/device_service.py',
    'api/api/services/relay_ingest.py',
    'mqtt-bridge/mqtt_telemetry_bridge.py',
]
SERVICES = Path(__file__).resolve().parents[3]


def _written_labels():
    """Every source name the ingest code writes next to a reading."""
    labels = set()
    for name in WRITERS:
        text = (SERVICES / name).read_text()
        for line in re.findall(r"""(?:['"]source['"]:|\[['"](?:source|forwarded_by)['"]\] *=) *(['"][a-z0-9_]+['"][^,\n]*)""", text):
            labels.update(re.findall(r"""['"]([a-z0-9_]+)['"]""", line))
    return labels


def test_a_new_telemetry_writer_is_added_to_the_list_above():
    found = {path.relative_to(SERVICES).as_posix() for path in (SERVICES / 'api/api').rglob('*.py')
             if re.search(r"telemetry\.insert_(one|many)\(", path.read_text())}
    assert found <= set(WRITERS)


def test_every_label_the_ingest_code_writes_is_recognised():
    labels = _written_labels()
    assert {'api_v1_telemetry', 'device_api', 'device_api_batch', 'mqtt_bridge', 'mqtt_bridge_vault',
            'gateway_proxy'} <= labels
    assert sorted(label for label in labels if transport_of(label) is None) == []
