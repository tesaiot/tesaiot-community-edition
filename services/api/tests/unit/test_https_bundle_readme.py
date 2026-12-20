# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""The README of the HTTPS bundle names what the bundle really holds."""

import io
import sys
import types
import zipfile
from unittest.mock import MagicMock

import pytest

pytest.importorskip('flask')

from loading import API_DIR, Api, Collection  # noqa: E402

CERT = '-----BEGIN CERTIFICATE-----\nissued\n-----END CERTIFICATE-----'
KEY = '-----BEGIN PRIVATE KEY-----\nstored\n-----END PRIVATE KEY-----'
DEVICE = {'_id': 'a1', 'device_id': 'dev-1', 'organization_id': 'org-1', 'certificate': CERT,
          'private_key': KEY, 'certificate_chain': [CERT], 'auth_mode': 'mutual_tls'}
ADMIN = {'email': 'admin@one.test', 'role': 'organization_admin', 'organization_id': 'org-1'}


@pytest.fixture(scope='module')
def archive():
    api = Api('ce_api_https_bundle')
    db = MagicMock()
    db.devices = Collection(DEVICE)
    db.org_policies = Collection()
    api.stand_in('core.database', get_db=lambda: db, get_vault=lambda: None)
    for name in ('services.audit_service', 'services.notification_service',
                 'services.notification_acl_service', 'services.auto_device_registration_service',
                 'services.key_encryption_service'):
        api.stand_in(name)
    api.load('core.rbac')
    api.load('services.public_key')
    with pytest.MonkeyPatch.context() as patch:
        package = types.ModuleType('api')
        package.__path__ = [API_DIR]
        patch.setitem(sys.modules, 'api', package)
        service = api.load('services.certificate_service')
    content, _ = service.download_certificate_file('dev-1', 'https-mtls-bundle', ADMIN, skip_audit=True)
    return zipfile.ZipFile(io.BytesIO(content))


def test_every_file_named_is_there_and_every_file_is_named(archive):
    listed = archive.read('README.txt').decode().split('Includes:\n')[1].split('\n\n')[0]
    assert {line[2:] for line in listed.splitlines()} == set(archive.namelist()) - {'README.txt'}
