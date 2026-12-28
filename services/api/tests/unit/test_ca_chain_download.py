# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

""""Download CA Certificate Chain" gives the intermediate and the root.

The real route is called with a Vault stand-in that answers as Vault does:
``pki-int/cert/ca`` is the intermediate alone, ``pki-int/cert/ca_chain`` is both.
"""

import sys

import pytest

pytest.importorskip('flask')

from test_certificate_history_scope import ROOT, app, certificates, modules  # noqa: E402,F401  (fixtures)


def _pem(body, kind='CERTIFICATE'):
    return f'-----BEGIN {kind}-----\n{body}\n-----END {kind}-----'


INTERMEDIATE, ROOT_CA = _pem('aW50ZXJtZWRpYXRl'), _pem('cm9vdA==')
VAULT = {
    'pki-int/cert/ca': {'data': {'certificate': INTERMEDIATE}},
    'pki-int/cert/ca_chain': {'data': {
        'certificate': INTERMEDIATE + '\n' + ROOT_CA + '\n' + _pem('a2V5', 'PRIVATE KEY')}},
}


def test_the_download_holds_the_whole_chain_and_certificates_only(certificates, monkeypatch):  # noqa: F811
    vault = type('Vault', (), {'read': staticmethod(VAULT.get)})()
    monkeypatch.setattr(sys.modules[f'{ROOT}.controllers.certificates'], 'get_vault', lambda: vault)
    answer = certificates.read('organization_admin', 'ca-chain')
    assert answer.status_code == 200
    assert answer.data.decode() == INTERMEDIATE + '\n' + ROOT_CA + '\n'
