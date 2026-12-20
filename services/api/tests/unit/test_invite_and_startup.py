# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""The link in an invitation, and the organization a device without one gets."""

import types
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip('flask')
pytest.importorskip('bson')

from loading import Api  # noqa: E402


def test_an_invitation_link_carries_the_whole_address(monkeypatch):
    api = Api('ce_api_invite')
    users = types.SimpleNamespace(find_one=lambda *_: None,
                                  insert_one=lambda *_: types.SimpleNamespace(inserted_id='1'),
                                  delete_one=lambda *_: None)
    db = types.SimpleNamespace(users=users, organizations=types.SimpleNamespace(find_one=lambda *_: None))
    api.stand_in('core.database', get_db=lambda: db)
    api.stand_in('core.rbac', RBAC=types.SimpleNamespace(
        canonicalize_role=lambda role: role, may_assign=lambda *_: True,
        is_platform_admin=lambda _: False), Role=types.SimpleNamespace(
        SUPER_ADMIN=types.SimpleNamespace(value='super_admin')))
    for name in ('services.otp_service', 'services.email_service', 'services.logging_service',
                 'services.user_service'):
        api.stand_in(name)
    invite = api.load('services.user_service_otp')
    invite.otp_service = types.SimpleNamespace(
        generate_otp=lambda **_: types.SimpleNamespace(success=True, otp_code='000000'))
    sent = []
    invite.send_email_sync = lambda **kw: sent.append(kw) or {'success': True}

    admin = {'_id': '1', 'role': 'organization_admin', 'organization_id': 'org-1'}
    invite.create_user_with_otp({'email': 'name+lab@one.test', 'name': 'Name', 'role': 'user'}, admin)

    link = sent[0]['template_data']['verification_url']
    assert parse_qs(urlsplit(link).query)['email'] == ['name+lab@one.test']


def test_a_device_without_an_organization_gets_the_installations(monkeypatch):
    monkeypatch.setenv('DEFAULT_ORG_ID', 'org-of-this-site')
    api = Api('ce_api_startup')
    written = []
    devices = types.SimpleNamespace(find=lambda *_: [{'_id': 'a'}],
                                    update_one=lambda _, update: written.append(update['$set']['organization_id']))
    service = api.load('services.database_init_service').DatabaseInitService(types.SimpleNamespace(devices=devices))
    service._fix_device_organization_ids()
    assert written == ['org-of-this-site']
