# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Hardening: each location of the 443 listener that proxies to the API sets the
headers the listener clears."""

import os
import re

CONF = os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', 'config', 'nginx', 'conf.d', '20-admin-api.conf')
CLEARED = re.compile(r'^\s*proxy_set_header\s+(\S+)\s+"";', re.M)


def test_the_api_locations_clear_what_the_listener_clears():
    with open(CONF, encoding='utf-8') as handle:
        conf = handle.read()
    wanted = set(CLEARED.findall(conf[:conf.index('location ')]))
    assert wanted
    locations = dict(re.findall(r'^    location ([^{]+?) \{\n(.*?)^    \}', conf, re.M | re.S))
    to_api = {name: body for name, body in locations.items() if '_upstream tesa-api:' in body}
    assert set(to_api) == {'/api/', '= /ws'}
    for name, body in to_api.items():
        assert set(CLEARED.findall(body)) >= wanted, name
