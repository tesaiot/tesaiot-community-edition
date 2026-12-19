# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Which roles an account may give, and who reads which log rows."""

import importlib.util
import os
import types

import pytest

pytest.importorskip('flask')

API = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'api')


def _rbac():
    spec = importlib.util.spec_from_file_location('role_rules', os.path.join(API, 'core', 'rbac.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.RBAC


@pytest.fixture(scope='module')
def rbac():
    return _rbac()


@pytest.mark.parametrize('actor, role', [
    ('organization_admin', 'organization_admin'), ('organization_admin', 'admin'), ('admin', 'organization_admin'),
    ('admin', 'org_user'), ('admin', 'user'), ('admin', 'device'), ('admin', 'operator'),
    ('super_admin', 'super_admin'), ('super_admin', 'service'),
])
def test_a_role_up_to_your_own_can_be_given(rbac, actor, role):
    assert rbac.may_assign({'role': actor}, role)


@pytest.mark.parametrize('actor, role', [
    ('organization_admin', 'super_admin'), ('admin', 'super_admin'), ('admin', 'service'),
    ('organization_admin', 'platform_admin'), ('manager', 'admin'), ('org_user', 'admin'),
    ('admin', 'owner'), ('admin', ''), ('admin', None), ('admin', ['user']), ('nobody', 'admin'),
])
def test_nothing_above_it_and_nothing_unknown(rbac, actor, role):
    assert not rbac.may_assign({'role': actor}, role)


@pytest.fixture
def logs(monkeypatch):
    """controllers/logs.py's scope rule, with the organisation rule it builds on."""
    source = open(os.path.join(API, 'controllers', 'logs.py')).read()
    start = source.index('def _log_scope(user):')
    rbac = _rbac()

    def organisation_filter(user):
        return {'organization_id': user['organization_id']} if user.get('organization_id') else None

    names = {'organisation_filter': organisation_filter, 'RBAC': rbac,
             'Config': types.SimpleNamespace(DEFAULT_ORG_ID='default-org')}
    exec(source[start:source.index("@logs_bp.route('/'", start)], names)
    return names['_log_scope']


@pytest.mark.parametrize('user, scope', [
    ({'role': 'super_admin', 'organization_id': 'a'}, {}),
    ({'role': 'admin', 'organization_id': 'default-org'}, {'organization_id': 'default-org', 'or_unowned': True}),
    ({'role': 'admin', 'organization_id': 'a'}, {'organization_id': 'a'}),
    ({'role': 'organization_admin', 'organization_id': 'default-org'}, {'organization_id': 'default-org'}),
    ({'role': 'admin'}, None),
])
def test_who_reads_which_log_rows(logs, user, scope):
    assert logs(user) == scope
