"""A checkout of a release installs that release's images, not whatever is newest."""

import os
import re

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
IMAGES = ('tesa-api', 'tesa-admin-ui', 'tesa-mqtt-bridge')


def _read(name):
    with open(os.path.join(REPO, name), encoding='utf-8') as handle:
        return handle.read()


def test_compose_defaults_to_the_version_of_this_checkout():
    version = _read('VERSION.txt').strip()
    compose = _read('docker-compose.yml')
    tags = dict(re.findall(r'image: \$\{TESAIOT_REGISTRY:-ghcr\.io/tesaiot\}/([\w-]+):\$\{BUILD_TAG:-([^}]+)\}', compose))
    assert tags == {name: version for name in IMAGES}


def test_env_example_does_not_override_the_pin():
    assert not re.search(r'^BUILD_TAG=', _read('.env.example'), re.M)
