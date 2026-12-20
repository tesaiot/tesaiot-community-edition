# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
"""The TLS listeners nginx serves, as written under config/."""

import re
from pathlib import Path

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
