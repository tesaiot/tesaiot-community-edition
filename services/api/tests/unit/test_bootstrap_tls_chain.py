# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""nginx and APISIX present the bootstrap server certificate with its CA.

scripts/generate-secrets.sh writes config/tls/server-cert.pem, which nginx
sends on 443 and 9444 and which is copied into the APISIX ssls block for 9443.
Up to v1.3.8 the file held the leaf alone. Measured on a live v1.3.8 install:
``openssl s_client -showcerts -connect localhost:443`` listed one certificate,
issued by "TESAIoT Community Edition Bootstrap CA", and a client that takes its
trust anchor from the presented chain (BENTO Scene) failed the TLS handshake.
With ca-bundle.pem appended to server-cert.pem and nginx restarted, the server
sent two certificates and the same client connected.

Held here, by running the script in a scratch copy of the repository:

* a fresh install writes the leaf followed by the CA that signed it, and the
  APISIX ssls block carries the same two certificates;
* a second run changes nothing;
* an existing install whose server-cert.pem holds the leaf alone gains its CA
  on the next run, and the next run after that adds nothing. The CA is chosen by
  signature, not by name: an older bootstrap CA with the same name and the Vault
  chain that init-vault-pki.sh appends to ca-bundle.pem are both left out;
* a certificate the operator put there whose issuer is not in ca-bundle.pem is
  left as it is;
* ``--domain`` (``make set-domain``) issues a new leaf and sends the new CA;
* a running nginx is reloaded when the file changed, and only then.

The script runs with a stand-in ``docker`` first on PATH that only records its
arguments, so no test touches a real container.
"""

import hashlib
import os
import re
import shutil
import stat
import subprocess

import pytest

if not (shutil.which('bash') and shutil.which('openssl')):
    pytest.skip('needs bash and openssl', allow_module_level=True)

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.abspath(os.path.join(_HERE, '..', '..', '..', '..'))

# What generate-secrets.sh reads. Copied one by one rather than as whole
# directories, so a developer's own config/tls and rendered secrets never enter
# the scratch copy.
_FILES = (
    'scripts/generate-secrets.sh',
    'scripts/lib.sh',
    '.env.example',
    'config/emqx/emqx.conf.tpl',
    'config/emqx/auth-built-in-db-bootstrap.csv.tpl',
    'config/nginx/conf.d/30-iot-mtls.conf.tpl',
    'config/apisix/config.yaml.tpl',
    'config/apisix/apisix.yaml.tpl',
)

_PEM = re.compile(r'-----BEGIN CERTIFICATE-----\n.*?-----END CERTIFICATE-----\n', re.S)
_BOOTSTRAP_SUBJECT = '/O=TESAIoT Community Edition/CN=TESAIoT Community Edition Bootstrap CA'
_NGINX_RELOAD = 'exec tesa-nginx nginx -s reload'


def _openssl(*args, data=None):
    r = subprocess.run(['openssl', *args], input=data, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _name(pem, which):
    """subject or issuer of one PEM certificate, as one RFC 2253 string."""
    out = _openssl('x509', '-noout', f'-{which}', '-nameopt', 'RFC2253', data=pem)
    return out.split('=', 1)[1]


def _sha256(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


class Install:
    def __init__(self, root):
        self.root = root
        self.tls = os.path.join(root, 'config', 'tls')
        self.cert = os.path.join(self.tls, 'server-cert.pem')
        self.key = os.path.join(self.tls, 'server-key.pem')
        self.bundle = os.path.join(self.tls, 'ca-bundle.pem')
        self.calls = os.path.join(root, 'docker-calls.log')
        for rel in _FILES:
            dst = os.path.join(root, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(_REPO, rel), dst)
        os.makedirs(os.path.join(root, 'config', 'mongodb'), exist_ok=True)
        fakebin = os.path.join(root, 'fakebin')
        os.makedirs(fakebin)
        docker = os.path.join(fakebin, 'docker')
        with open(docker, 'w') as f:
            f.write(f'#!/bin/sh\necho "$*" >> "{self.calls}"\n')
        os.chmod(docker, 0o755)
        self.env = dict(os.environ, PATH=fakebin + os.pathsep + os.environ['PATH'])

    def run(self, *args):
        """Run generate-secrets.sh; return its output and the docker calls it made."""
        if os.path.exists(self.calls):
            os.remove(self.calls)
        r = subprocess.run(['bash', os.path.join(self.root, 'scripts', 'generate-secrets.sh'), *args],
                           env=self.env, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        calls = []
        if os.path.exists(self.calls):
            with open(self.calls) as f:
                calls = f.read().splitlines()
        return r.stdout + r.stderr, calls

    def read(self, path):
        with open(path) as f:
            return f.read()

    def certs(self, path):
        return _PEM.findall(self.read(path))

    def make_ca(self, name, subject):
        """A self-signed CA that generate-secrets.sh did not create."""
        key = os.path.join(self.root, f'{name}-key.pem')
        crt = os.path.join(self.root, f'{name}.pem')
        _openssl('req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes',
                 '-keyout', key, '-out', crt, '-days', '30', '-subj', subject,
                 '-addext', 'basicConstraints=critical,CA:TRUE',
                 '-addext', 'keyUsage=critical,keyCertSign,cRLSign')
        return key, crt


@pytest.fixture()
def ce(tmp_path):
    return Install(str(tmp_path))


def _assert_leaf_then_its_ca(ce, cn):
    certs = ce.certs(ce.cert)
    assert len(certs) == 2, f'server-cert.pem holds {len(certs)} certificate(s), expected leaf + CA'
    leaf, ca = certs
    assert f'CN={cn}' in _name(leaf, 'subject')
    assert _name(ca, 'subject') == _name(leaf, 'issuer') == _name(ca, 'issuer')
    # The CA sent is the one ca-bundle.pem starts with (the bootstrap CA).
    assert ca == ce.certs(ce.bundle)[0]
    # What a client that pins the CA from the presented chain does: trust the
    # last certificate sent and nothing else, then verify the leaf against it.
    anchor = os.path.join(ce.root, 'anchor.pem')
    leaf_file = os.path.join(ce.root, 'leaf.pem')
    with open(anchor, 'w') as f:
        f.write(ca)
    with open(leaf_file, 'w') as f:
        f.write(leaf)
    assert _openssl('verify', '-CAfile', anchor, leaf_file).endswith(': OK')
    assert stat.S_IMODE(os.stat(ce.cert).st_mode) == 0o644
    return leaf, ca


class TestFreshInstall:
    def test_sends_the_leaf_then_the_ca_that_signed_it(self, ce):
        ce.run()
        _assert_leaf_then_its_ca(ce, 'localhost')

    def test_apisix_carries_the_same_chain(self, ce):
        ce.run()
        with open(os.path.join(ce.root, 'config', 'apisix', 'apisix.yaml')) as f:
            yaml = f.read()
        block = re.search(r'    cert: \|\n((?:      .*\n)+)', yaml).group(1)
        sent = ''.join(line[6:] + '\n' for line in block.splitlines())
        assert len(_PEM.findall(sent)) == 2
        assert _PEM.findall(sent) == ce.certs(ce.cert)

    def test_second_run_adds_nothing(self, ce):
        ce.run()
        before = ce.read(ce.cert)
        out, calls = ce.run()
        assert ce.read(ce.cert) == before
        assert len(ce.certs(ce.cert)) == 2
        assert _NGINX_RELOAD not in calls
        assert 'server cert already present' in out


class TestExistingInstall:
    def _v138(self, ce):
        """A v1.3.8 install: leaf alone in server-cert.pem, then init-pki ran."""
        ce.run()
        leaf, ca = ce.certs(ce.cert)
        with open(ce.cert, 'w') as f:
            f.write(leaf)
        # An older bootstrap CA with the very same name ahead of the real one,
        # and a Vault-like chain after it, as init-vault-pki.sh appends it.
        _, old = ce.make_ca('old-bootstrap', _BOOTSTRAP_SUBJECT)
        _, vault = ce.make_ca('vault-root', '/CN=TESAIoT Root CA')
        with open(ce.bundle, 'w') as f:
            f.write(ce.read(old) + ca + ce.read(vault))
        return leaf, ca

    def test_leaf_only_cert_gains_its_own_ca_and_nginx_reloads(self, ce):
        leaf, ca = self._v138(ce)
        key = _sha256(ce.key)
        out, calls = ce.run()
        assert ce.certs(ce.cert) == [leaf, ca], 'expected the leaf, then the CA that signed it, nothing else'
        assert _sha256(ce.key) == key, 'the private key must not change'
        assert _NGINX_RELOAD in calls
        assert 'now carries its CA chain' in out

    def test_run_after_the_upgrade_adds_nothing(self, ce):
        self._v138(ce)
        ce.run()
        before = ce.read(ce.cert)
        _, calls = ce.run()
        assert ce.read(ce.cert) == before
        assert _NGINX_RELOAD not in calls

    def test_operator_certificate_is_left_alone(self, ce):
        ce.run()
        ca_key, ca = ce.make_ca('operator-ca', '/CN=Operator CA')
        csr = os.path.join(ce.root, 'op.csr')
        _openssl('req', '-new', '-key', ce.key, '-subj', '/CN=localhost', '-out', csr)
        _openssl('x509', '-req', '-in', csr, '-CA', ca, '-CAkey', ca_key, '-CAcreateserial',
                 '-days', '30', '-out', ce.cert)
        before = ce.read(ce.cert)
        out, calls = ce.run()
        assert ce.read(ce.cert) == before
        assert _NGINX_RELOAD not in calls
        assert 'no CA in ca-bundle.pem verifies it' in out


class TestSetDomain:
    def test_new_domain_sends_the_new_leaf_and_the_new_ca(self, ce):
        ce.run()
        _, old_ca = ce.certs(ce.cert)
        _, calls = ce.run('--domain=iot.example.com')
        _, ca = _assert_leaf_then_its_ca(ce, 'iot.example.com')
        assert ca != old_ca
        assert _NGINX_RELOAD in calls


class TestAddressAsDomain:
    """`make set-domain DOMAIN=<IPv4>`: clients verify an address against IP: entries only."""

    def _verify(self, ce, *how):
        leaf, _ = ce.certs(ce.cert)
        leaf_file = os.path.join(ce.root, 'leaf.pem')
        with open(leaf_file, 'w') as f:
            f.write(leaf)
        return subprocess.run(['openssl', 'verify', '-CAfile', ce.bundle, *how, leaf_file],
                              capture_output=True, text=True)

    def _env(self, ce, key):
        return re.search(rf'^{key}=(.*)$', ce.read(os.path.join(ce.root, '.env')), re.M).group(1)

    def test_leaf_verifies_for_the_address(self, ce):
        ce.run()
        ce.run('--domain=192.168.77.5')
        r = self._verify(ce, '-verify_ip', '192.168.77.5')
        assert r.returncode == 0, r.stderr
        assert self._verify(ce, '-verify_ip', '127.0.0.1').returncode == 0
        assert self._verify(ce, '-verify_hostname', 'localhost').returncode == 0
        assert self._verify(ce, '-verify_ip', '192.168.77.6').returncode != 0

    def test_broker_certificate_gets_the_address_once(self, ce):
        ce.run()
        ce.run('--domain=192.168.77.5')
        ce.run()
        assert self._env(ce, 'EMQX_CERT_IP_SANS') == '127.0.0.1,192.168.77.5'

    def test_a_name_is_still_a_name(self, ce):
        ce.run()
        ce.run('--domain=iot.example.com')
        assert self._verify(ce, '-verify_hostname', 'iot.example.com').returncode == 0
        assert self._env(ce, 'EMQX_CERT_IP_SANS') == '127.0.0.1'

    def test_an_address_is_not_listed_among_the_broker_names(self, ce):
        ce.run()
        ce.run('--domain=192.168.77.5')
        assert self._env(ce, 'EMQX_CERT_ALT_NAMES') == 'localhost,mqtt.localhost,tesa-emqx'

    def test_a_replaced_address_leaves_the_broker_certificate(self, ce):
        ce.run()
        ce.run('--domain=192.168.77.5')
        ce.run('--domain=192.168.77.6')
        assert self._env(ce, 'EMQX_CERT_IP_SANS') == '127.0.0.1,192.168.77.6'
        ce.run('--domain=iot.example.com')
        assert self._env(ce, 'EMQX_CERT_IP_SANS') == '127.0.0.1'

    def test_the_same_address_again_repairs_an_older_certificate(self, ce):
        """Releases up to v1.3.9 wrote DNS:<address>; set-domain with it again must fix that."""
        ce.run()
        ce.run('--domain=192.168.77.5')
        # What v1.3.9 left behind: a bootstrap certificate naming the address as DNS:.
        key, ca = ce.make_ca('old-bootstrap', _BOOTSTRAP_SUBJECT)
        csr, ext = os.path.join(ce.root, 'old.csr'), os.path.join(ce.root, 'old.cnf')
        _openssl('req', '-new', '-key', ce.key, '-subj', '/CN=192.168.77.5', '-out', csr)
        with open(ext, 'w') as f:
            f.write('subjectAltName = DNS:192.168.77.5,DNS:localhost\n')
        _openssl('x509', '-req', '-in', csr, '-CA', ca, '-CAkey', key, '-CAcreateserial',
                 '-days', '30', '-extfile', ext, '-out', ce.cert)
        with open(ce.cert, 'a') as f:
            f.write(ce.read(ca))
        shutil.copy2(ca, ce.bundle)
        assert self._verify(ce, '-verify_ip', '192.168.77.5').returncode != 0
        env_file = os.path.join(ce.root, '.env')
        text = re.sub(r'^EMQX_CERT_ALT_NAMES=.*$',
                      'EMQX_CERT_ALT_NAMES=192.168.77.5,mqtt.192.168.77.5,localhost,tesa-emqx',
                      ce.read(env_file), flags=re.M)
        with open(env_file, 'w') as f:
            f.write(text)
        ce.run('--domain=192.168.77.5')
        r = self._verify(ce, '-verify_ip', '192.168.77.5')
        assert r.returncode == 0, r.stderr
        assert self._env(ce, 'EMQX_CERT_ALT_NAMES') == 'localhost,mqtt.localhost,tesa-emqx'
        _, calls = ce.run('--domain=192.168.77.5')
        assert _NGINX_RELOAD not in calls

    @pytest.mark.parametrize('value', ['010.0.0.1', '1.2.3', '999.1.1.1', '0.0.0.0'])
    def test_an_unusable_address_is_refused(self, ce, value):
        ce.run()
        r = subprocess.run(['bash', os.path.join(ce.root, 'scripts', 'generate-secrets.sh'), f'--domain={value}'],
                           env=ce.env, capture_output=True, text=True)
        assert r.returncode != 0
        assert self._env(ce, 'DOMAIN') == 'localhost'

    def test_apisix_answers_an_address_without_sni(self, ce):
        cfg = os.path.join(ce.root, 'config', 'apisix', 'config.yaml')
        ce.run()
        assert 'fallback_sni:' not in ce.read(cfg)
        _, calls = ce.run('--domain=192.168.77.5')
        assert re.search(r'^    fallback_sni: "192\.168\.77\.5"$', ce.read(cfg), re.M)
        assert 'restart tesa-apisix' in calls
        ce.run('--domain=iot.example.com')
        assert 'fallback_sni:' not in ce.read(cfg)

    def test_an_operators_certificate_is_left_alone(self, ce):
        ce.run()
        ce.run('--domain=192.168.77.5')
        _, own = ce.make_ca('own', '/CN=Operator CA')
        shutil.copy2(own, ce.cert)
        ce.run('--domain=192.168.77.5')
        assert ce.read(ce.cert) == ce.read(own)


class TestBrokerCertificateNames:
    """vault-agent keeps an unexpired certificate, so changed names must drop the old bundles."""

    _SCRIPT = os.path.join(_REPO, 'config', 'vault-agent', 'scripts', 'reissue-on-name-change.sh')

    def _start(self, cert_dir, ip_sans):
        env = dict(os.environ, CERT_DIR=str(cert_dir), EMQX_CERT_CN='localhost',
                   EMQX_CERT_ALT_NAMES='localhost,tesa-emqx', EMQX_CERT_IP_SANS=ip_sans)
        subprocess.run(['sh', self._SCRIPT], env=env, check=True, capture_output=True)

    def _issued(self, cert_dir):
        for name in ('emqx-bundle.pem', 'emqx-ecdsa-bundle.pem', 'cert-with-chain.pem'):
            (cert_dir / name).write_text('x')

    def test_bundles_go_only_when_the_names_change(self, tmp_path):
        self._start(tmp_path, '127.0.0.1')
        self._issued(tmp_path)
        self._start(tmp_path, '127.0.0.1')
        assert (tmp_path / 'emqx-bundle.pem').exists()
        self._start(tmp_path, '127.0.0.1,192.168.77.5')
        assert not (tmp_path / 'emqx-bundle.pem').exists()
        assert not (tmp_path / 'emqx-ecdsa-bundle.pem').exists()
        # What EMQX is serving stays until the new certificate is written over it.
        assert (tmp_path / 'cert-with-chain.pem').exists()

    def test_an_upgraded_install_issues_once(self, tmp_path):
        self._issued(tmp_path)
        self._start(tmp_path, '127.0.0.1')
        assert not (tmp_path / 'emqx-bundle.pem').exists()

    def test_emqx_looks_at_its_certificate_files_often(self):
        """Its PEM cache would otherwise keep sending the old certificate for two minutes."""
        with open(os.path.join(_REPO, 'docker-compose.yml')) as f:
            assert 'ERL_ZFLAGS: "-ssl ssl_pem_cache_clean 10000"' in f.read()
