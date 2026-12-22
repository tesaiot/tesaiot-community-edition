# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""ca-root.pem in the Server-TLS bundle is one self-signed certificate.

The real bundle route is called; the database is a stand-in and the CA chain is
made here. Flask, cryptography and requests are needed; where they are not
installed the module is skipped.
"""

import datetime
import importlib.util
import io
import os
import sys
import types
import zipfile

import pytest

flask = pytest.importorskip('flask')
pytest.importorskip('cryptography')
pytest.importorskip('requests')

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

_API_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'api'))
ROOT = 'ce_api_ca_root'


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'{ROOT}.{name}', os.path.join(_API_DIR, *name.split('.')) + '.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _package(name, **attributes):
    module = types.ModuleType(name)
    module.__path__ = []
    module.__dict__.update(attributes)
    sys.modules[name] = module


class _Devices:
    def find_one(self, query, *_):
        return {'device_id': query['device_id'], 'name': 'Board'}


for _name in (ROOT, f'{ROOT}.core', f'{ROOT}.controllers', f'{ROOT}.utils'):
    _package(_name)
_package(f'{ROOT}.core.auth', require_auth=lambda view: view)
_package(f'{ROOT}.core.database', get_db=lambda: types.SimpleNamespace(devices=_Devices()))

ca_root = _load('core.ca_root')
_load('core.rbac')
_load('utils.bundle_policy')
bundle = _load('controllers.server_tls_bundle')


def _ca(name, issuer=None):
    """(certificate, key) of a CA; self-signed when no issuer is given."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    issuer_cert, issuer_key = issuer or (None, key)
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer_cert.subject if issuer_cert else subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(issuer_key, hashes.SHA256()))
    return cert, key


def _pem(ca):
    return ca[0].public_bytes(serialization.Encoding.PEM).decode()


ROOT_CA = _ca('Root')
INTERMEDIATE = _ca('Intermediate', ROOT_CA)
CHAIN = _pem(INTERMEDIATE) + _pem(ROOT_CA)


@pytest.mark.parametrize('chain', [CHAIN, _pem(ROOT_CA), CHAIN + _pem(ROOT_CA)],
                         ids=['chain', 'root alone', 'root twice'])
def test_the_root_is_returned_alone(chain):
    assert ca_root.root_ca_pem(chain) == _pem(ROOT_CA)


@pytest.mark.parametrize('chain', ['', _pem(INTERMEDIATE), CHAIN + _pem(_ca('Other root')),
                                   '-----BEGIN CERTIFICATE-----\nbm8=\n-----END CERTIFICATE-----\n'],
                         ids=['empty', 'no root', 'two roots', 'not a certificate'])
def test_no_file_when_there_is_not_exactly_one_root(chain):
    assert ca_root.root_ca_pem(chain) is None


def _download(monkeypatch, chain):
    monkeypatch.setattr(bundle, '_fetch_ca_chain_pems', lambda: chain)
    app = flask.Flask(__name__)
    with app.test_request_context('/?flavor=https'):
        flask.g.current_user = {'email': 'admin@one.test'}
        response = bundle.download_server_tls_bundle('board-1')
    return zipfile.ZipFile(io.BytesIO(response.get_data()))


def test_the_bundle_carries_one_self_signed_certificate(monkeypatch):
    archive = _download(monkeypatch, CHAIN)
    pem = archive.read('ca-root.pem')
    assert pem.count(b'BEGIN CERTIFICATE') == 1
    cert = x509.load_pem_x509_certificate(pem)
    cert.verify_directly_issued_by(cert)
    assert archive.read('ca-chain.pem').count(b'BEGIN CERTIFICATE') == 2
    assert 'ca-root.pem' in archive.read('README.txt').decode()


def test_the_bundle_leaves_the_file_out_without_a_root(monkeypatch):
    archive = _download(monkeypatch, _pem(INTERMEDIATE))
    assert 'ca-root.pem' not in archive.namelist()
    assert 'ca-root.pem' not in archive.read('README.txt').decode()
