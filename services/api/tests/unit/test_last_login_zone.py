# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
"""The last login is sent with its offset, so a browser in any zone shows the right moment."""

import ast
import importlib.util
import time
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

_API = Path(__file__).resolve().parents[2] / 'api'


class _ObjectId(str):
    @staticmethod
    def is_valid(value):
        return False


def _get_all_users(users):
    """get_all_users alone: importing its module needs the whole server."""
    spec = importlib.util.spec_from_file_location('timefmt_under_test', _API / 'utils' / 'timefmt.py')
    timefmt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(timefmt)
    tree = ast.parse((_API / 'services' / 'user_service.py').read_text(encoding='utf-8'))
    wanted = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'get_all_users']
    database = types.SimpleNamespace(
        organizations=types.SimpleNamespace(find_one=lambda query: {'_id': 'o1', 'organization_id': 'org-1'}),
        users=types.SimpleNamespace(find=lambda query: users))
    namespace = {
        'RBAC': types.SimpleNamespace(has_permission=lambda *a: True, is_platform_admin=lambda u: False,
                                      canonicalize_role=lambda r: r),
        'Permission': types.SimpleNamespace(USER_VIEW=1), 'ObjectId': _ObjectId,
        'get_db': lambda: database, 'iso_from_local_naive': timefmt.iso_from_local_naive,
        'logger': types.SimpleNamespace(info=lambda *a: None, warning=lambda *a: None, error=lambda *a: None),
    }
    exec(compile(ast.Module(body=wanted, type_ignores=[]), 'user_service.py', 'exec'), namespace)
    return namespace['get_all_users']({'email': 'a@one.test', 'role': 'organization_admin', 'organization_id': 'org-1'})


@pytest.fixture
def bangkok(monkeypatch):
    monkeypatch.setenv('TZ', 'Asia/Bangkok')
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_last_login_carries_the_offset_of_the_clock_that_wrote_it(bangkok):
    # sign-in stores datetime.now(): the server's local time, with no zone
    (user,) = _get_all_users([{'email': 'b@one.test', 'last_login': datetime(2026, 12, 20, 0, 30)}])

    sent = datetime.fromisoformat(user['last_login'])
    assert sent.tzinfo is not None
    assert sent == datetime(2026, 12, 19, 17, 30, tzinfo=timezone.utc)


def test_a_user_who_never_signed_in_has_no_last_login(bangkok):
    (user,) = _get_all_users([{'email': 'b@one.test'}])

    assert not user['last_login']
