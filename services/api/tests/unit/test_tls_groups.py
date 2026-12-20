# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
"""The TLS listeners nginx serves, as written under config/."""

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip('yaml')

ROOT = Path(__file__).resolve().parents[4]
GROUPS = "X25519MLKEM768:X25519:prime256v1:secp384r1"


def _tls_servers():
    """(file, body) for every `server` block that listens with TLS."""
    for path in sorted((ROOT / "config").rglob("*")):
        if not path.is_file() or not path.name.endswith((".conf", ".conf.tpl")):
            continue
        text = re.sub(r"(?m)#.*$", "", path.read_text(encoding="utf-8"))
        for start in re.finditer(r"(?m)^\s*server\s*\{", text):
            depth, end = 1, start.end()
            while depth and end < len(text):
                depth += {"{": 1, "}": -1}.get(text[end], 0)
                end += 1
            body = text[start.end():end]
            if re.search(r"\blisten\s+[^;]*\bssl\b", body):
                yield path.relative_to(ROOT).as_posix(), body


def test_every_nginx_tls_server_lists_the_same_groups():
    servers = list(_tls_servers())
    assert {"config/nginx/conf.d/20-admin-api.conf",
            "config/nginx/conf.d/30-iot-mtls.conf.tpl"} <= {f for f, _ in servers}
    wrong = {
        f: re.findall(r"\bssl_ecdh_curve\s+([^;]+);", body)
        for f, body in servers
        if re.findall(r"\bssl_ecdh_curve\s+([^;]+);", body) != [GROUPS]
    }
    assert wrong == {}


# Password MQTT: nginx ends TLS in front of the broker and passes the client's
# address on with the PROXY protocol.

TLS13 = {"TLS_AES_256_GCM_SHA384", "TLS_AES_128_GCM_SHA256",
         "TLS_CHACHA20_POLY1305_SHA256"}


def _listener(name):
    text = (ROOT / "config/emqx/emqx.conf.tpl").read_text(encoding="utf-8")
    found = re.search(r"(?ms)^listeners\.%s\s*\{(.*?)^\}" % re.escape(name), text)
    assert found, f"no listener {name}"
    return found.group(1)


def _compose():
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


def _published():
    """(service, host port, container port) for every published port."""
    for name, service in _compose()["services"].items():
        for spec in service.get("ports", []):
            parts = str(spec).split("/")[0].split(":")
            yield name, parts[-2], parts[-1]


def test_edge_listeners_need_the_proxy_protocol():
    for name, port in (("tcp.edge", 18884), ("ws.edge", 18085)):
        body = _listener(name)
        assert re.search(r'bind\s*=\s*"0\.0\.0\.0:%d"' % port, body)
        assert re.search(r"(?m)^\s*proxy_protocol\s*=\s*true\s*$", body)


def test_edge_listeners_are_not_published():
    published = {p for _, host, container in _published() for p in (host, container)}
    assert not published & {"18884", "18085"}


def test_only_the_edge_publishes_8884_and_8084():
    for port in ("8884", "8084"):
        assert [(s, c) for s, host, c in _published() if host == port] == [("mqtt-edge", port)]


def test_edge_accepts_every_suite_the_broker_accepts():
    broker = set(re.findall(r'"([A-Z0-9_-]+)"',
                            re.search(r"(?s)ciphers\s*=\s*\[(.*?)\]",
                                      _listener("ssl.servertls")).group(1)))
    edge = dict(_tls_servers_by_port())["8884"]
    offered = set(re.search(r"\bssl_ciphers\s+([^;]+);", edge).group(1).split(":"))
    assert broker - offered - TLS13 == set()


def _tls_servers_by_port():
    for _, body in _tls_servers():
        for port in re.findall(r"\blisten\s+(\d+)\s+ssl\b", body):
            yield port, body


def test_websocket_listeners_use_the_connection_address():
    for name in ("ws.default", "wss.default", "ws.edge"):
        body = _listener(name)
        for key in ("proxy_address_header", "proxy_port_header"):
            assert re.search(r'(?m)^\s*websocket\.%s\s*=\s*""\s*$' % key, body), (name, key)


def test_what_the_edge_mounts_is_carried_by_the_repository():
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    for spec in _compose()["services"]["mqtt-edge"]["volumes"]:
        source = spec.split(":")[0]
        if source.startswith("./"):
            assert (ROOT / source).is_file(), source
            if source.endswith((".pem", ".key", ".crt")):  # ignored unless named
                assert "!" + source[2:] in ignore, source
