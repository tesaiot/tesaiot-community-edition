"""Sample code and generated headers must name the topics CE really uses."""

import os
import re

import pytest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))

# Every file CE ships that tells a device which topic to use.
SAMPLES = [
    'services/admin-ui/src/features/devices/components/DeviceCredentialsSection.tsx',
    'services/api/api/services/certificate_service.py',
    'services/api/api/services/local_certificate_generator.py',
    'services/api/api/templates/mqtt_client_config.h',
    'services/api/api/templates/mqtt_client_config_trustm.h',
    'examples/embedded-devices/rpi-servertls/mqtt_client.py',
    'examples/embedded-devices/esp32-servertls/esp32-servertls.ino',
    'examples/embedded-devices/esp32-servertls/README.md',
]

# a topic (or the end of one) that names "commands", up to the closing quote
COMMANDS = re.compile(r'[\w{}$+/]*/commands(?:/[\w#+]+)*(?=["\'`])|commands/\{device_id\}|/commands(?=["\'`])')
DEFINES = re.compile(r'#define\s+(COMMAND|TELEMETRY)_TOPIC\s+"([^"]*)"')


def _read(path):
    full = os.path.join(REPO, path)
    if not os.path.exists(full):
        pytest.fail(f'{path} is gone: update SAMPLES')
    with open(full, encoding='utf-8') as handle:
        return handle.read()


def test_ce_publishes_commands_on_the_config_topic():
    source = _read('services/api/api/controllers/device_commands.py')
    assert "topic = f'device/{device_id}/commands/config'" in source


@pytest.mark.parametrize('path', SAMPLES)
def test_samples_subscribe_where_ce_publishes(path):
    wrong = []
    for number, line in enumerate(_read(path).splitlines(), 1):
        for topic in COMMANDS.findall(line):
            if not re.search(r'(^|^.*[^s])/commands/(config|certificate|csr)$', topic):
                wrong.append(f'{number}: {topic}')
            elif topic.startswith('devices/'):
                wrong.append(f'{number}: {topic}')
    assert not wrong, wrong


@pytest.mark.parametrize('path', SAMPLES)
def test_header_topics_are_device_scoped(path):
    wrong = [(name, topic) for name, topic in DEFINES.findall(_read(path))
             if not topic.startswith('device/{device_id}/')]
    assert not wrong, wrong
