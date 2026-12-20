# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""An .env made up to 1.4.0 holds BUILD_TAG=latest, copied from .env.example.

The compose file names the version of the checkout when BUILD_TAG is unset, so
an upgraded install kept pulling and tagging "latest". generate-secrets.sh,
which the upgrade steps run, turns that old default off once.
"""

import os
import re
import stat

import test_bootstrap_tls_chain as bootstrap

ce = bootstrap.ce  # the fixture; it skips without bash and openssl


def active(env_text):
    return re.findall(r'(?m)^BUILD_TAG=(.*)$', env_text)


def upgraded(ce, line):
    """A first run, then ``line`` as an older install's .env would hold it, then the upgrade's run."""
    ce.run()
    env = os.path.join(ce.root, '.env')
    with open(env, 'a') as f:
        f.write(line + '\n')
    ce.run()
    return env


def test_the_old_default_is_turned_off(ce):
    env = upgraded(ce, 'BUILD_TAG=latest')
    assert active(ce.read(env)) == []
    assert stat.S_IMODE(os.stat(env).st_mode) == 0o600
    assert 'ADMIN_PASSWORD=' in ce.read(env)


def test_latest_set_again_afterwards_stays(ce):
    env = upgraded(ce, 'BUILD_TAG=latest')
    with open(env, 'a') as f:
        f.write('BUILD_TAG=latest\n')
    ce.run()
    assert active(ce.read(env)) == ['latest']


def test_a_tag_someone_chose_stays(ce):
    env = upgraded(ce, 'BUILD_TAG=1.4.0')
    assert active(ce.read(env)) == ['1.4.0']


def test_a_new_install_sets_no_tag(ce):
    ce.run()
    assert active(ce.read(os.path.join(ce.root, '.env'))) == []
