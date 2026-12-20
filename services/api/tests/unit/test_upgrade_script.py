# SPDX-License-Identifier: Apache-2.0
"""scripts/upgrade.sh against a real git repository; docker and make are stand-ins.

The stand-ins record what was asked of them, so these tests are about the order
of the steps, what is refused, and what happens when a step fails or the run is
cut off.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[4] / 'scripts' / 'upgrade.sh'

pytestmark = pytest.mark.skipif(
    not (shutil.which('git') and shutil.which('bash') and shutil.which('openssl')),
    reason='needs git, bash and openssl')

MAKE = r'''#!/bin/sh
echo "make $*" >> "$STUB/calls"
version=$(cat VERSION.txt)
case "$1" in
  backup) mkdir -p backups
          f="$PWD/backups/tesaiot-community-edition-20260101-000000.tar.gz"
          echo data > "$f"; echo "[ok] Backup written: $f" ;;
  health) [ ! -f "$STUB/unhealthy-$version" ] || exit 1 ;;
  init-db) if [ -f "$STUB/cut" ]; then rm "$STUB/cut"; kill -KILL $PPID; fi ;;
esac
exit 0
'''

DOCKER = r'''#!/bin/sh
echo "docker $*" >> "$STUB/calls"
case "$*" in
  inspect*tesa-api) echo "ghcr.io/tesaiot/tesa-api:$(cat "$STUB/running")" ;;
  "compose config --services") printf 'api\nnginx\n' ;;
  "compose config --images") echo "nginx:1" ;;
  "compose ps -a -q --status "*) awk -v s="$6" '$2 == s {print $1}' "$STUB/containers" 2>/dev/null ;;
  "compose ps -a -q") awk '{print $1}' "$STUB/containers" 2>/dev/null ;;
  "compose up -d --remove-orphans") cp VERSION.txt "$STUB/running" ;;
esac
exit 0
'''


def git(cwd, *args):
    return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def release(origin, version, env_keys, nginx):
    files = {
        'VERSION.txt': version + '\n',
        '.env.example': ''.join(f'{k}={v}\n' for k, v in env_keys),
        '.gitignore': '.env\nbackups/\n',
        'config/nginx/nginx.conf': nginx + '\n',
    }
    for name, text in files.items():
        (origin / name).parent.mkdir(parents=True, exist_ok=True)
        (origin / name).write_text(text)
    log = origin / 'CHANGELOG.md'
    old = log.read_text() if log.exists() else '# Changelog\n'
    head, _, rest = old.partition('\n')
    log.write_text(f'{head}\n\n## [{version}]\n\nAbout {version}.\n\n### Fixed\n\n- Thing of\n  {version}.\n{rest}')
    (origin / 'scripts').mkdir(exist_ok=True)
    shutil.copy(SCRIPT, origin / 'scripts' / 'upgrade.sh')
    git(origin, 'add', '-A')
    git(origin, 'commit', '-qm', version)
    git(origin, 'tag', 'v' + version)


class Install:
    def __init__(self, root):
        self.stub = root / 'stub'
        self.work = root / 'work'
        self.origin = root / 'origin'
        self.origin.mkdir()
        self.stub.mkdir()
        git(self.origin, 'init', '-q', '-b', 'main')
        release(self.origin, '1.0.0', [('DOMAIN', 'localhost'), ('PASSWORD', 'CHANGEME_P')], 'old')
        release(self.origin, '1.0.1', [('DOMAIN', 'localhost'), ('PASSWORD', 'CHANGEME_P'),
                                       ('NEW_OPTION', 'on'), ('NEW_SECRET', 'CHANGEME_S')], 'new')
        git(root, 'clone', '-q', str(self.origin), str(self.work))
        git(self.work, 'checkout', '-q', 'v1.0.0')
        (self.work / '.env').write_text('DOMAIN=localhost\nPASSWORD=mine')  # no final newline
        (self.stub / 'running').write_text('1.0.0')
        for name, text in (('make', MAKE), ('docker', DOCKER)):
            (self.stub / name).write_text(text)
            (self.stub / name).chmod(0o755)

    def run(self, *args, script=None, **env):
        script = script or self.work / 'scripts' / 'upgrade.sh'
        environment = {**os.environ, 'PATH': f'{self.stub}{os.pathsep}{os.environ["PATH"]}',
                       'STUB': str(self.stub), 'MIN_FREE_GB': '0', 'HEALTH_TIMEOUT': '0', **env}
        return subprocess.run(['bash', str(script), *args], cwd=self.work, env=environment,
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)

    def calls(self):
        log = self.stub / 'calls'
        return log.read_text().splitlines() if log.exists() else []

    def version(self):
        return (self.work / 'VERSION.txt').read_text().strip()


@pytest.fixture
def install(tmp_path):
    return Install(tmp_path)


def made(install):
    return [line.split()[1] for line in install.calls() if line.startswith('make ')]


def test_check_shows_what_changed_and_changes_nothing(install):
    before = git(install.work, 'rev-parse', 'HEAD')

    result = install.run('check')

    assert result.returncode == 0, result.stderr
    assert 'Installed: 1.0.0' in result.stdout and 'Newest:    1.0.1' in result.stdout
    assert 'Thing of 1.0.1.' in result.stdout and 'Thing of 1.0.0.' not in result.stdout
    assert git(install.work, 'rev-parse', 'HEAD') == before
    assert made(install) == []


def test_upgrade_backs_up_applies_and_checks(install):
    result = install.run(YES='1')

    assert result.returncode == 0, result.stdout + result.stderr
    assert install.version() == '1.0.1'
    assert made(install) == ['health', 'backup', 'secrets', 'init-pki', 'init-db', 'init-emqx', 'init-apisix', 'health']
    calls = install.calls()
    assert calls.index('make backup') < calls.index('docker compose up -d --remove-orphans')
    assert 'docker compose restart nginx' in calls  # its config file changed
    assert not (install.work / '.git' / 'upgrade-state').exists()


def test_only_a_container_never_started_is_removed_before_starting(install):
    (install.stub / 'containers').write_text('half created\nstopped exited\nup running\n')

    assert install.run(YES='1').returncode == 0
    calls = install.calls()
    assert [c for c in calls if c.startswith('docker rm')] == ['docker rm half']  # no -f, no -v
    assert calls.index('docker rm half') < calls.index('docker compose up -d --remove-orphans')
    assert not [c for c in calls if c.startswith('docker volume')]


def test_a_service_you_stopped_is_not_removed(install):
    (install.stub / 'containers').write_text('stopped exited\nup running\n')

    assert install.run(YES='1').returncode == 0
    assert not [c for c in install.calls() if c.startswith('docker rm')]


def test_new_env_keys_are_added_and_old_values_stay(install):
    assert install.run(YES='1').returncode == 0

    env = dict(line.split('=', 1) for line in (install.work / '.env').read_text().splitlines())
    assert env['PASSWORD'] == 'mine' and env['DOMAIN'] == 'localhost'
    assert env['NEW_OPTION'] == 'on'
    assert len(env['NEW_SECRET']) == 48 and 'CHANGEME' not in env['NEW_SECRET']


def test_it_asks_before_it_changes_anything(install):
    result = install.run()

    assert result.returncode != 0 and 'YES=1' in result.stderr
    assert install.version() == '1.0.0' and 'backup' not in made(install)


def test_an_edited_file_stops_it_and_is_named(install):
    (install.work / 'config' / 'nginx' / 'nginx.conf').write_text('my own\n')

    result = install.run(YES='1')

    assert result.returncode != 0 and 'config/nginx/nginx.conf' in result.stderr
    assert (install.work / 'config' / 'nginx' / 'nginx.conf').read_text() == 'my own\n'
    assert made(install) == []


def test_unhealthy_goes_back_and_names_the_backup(install):
    (install.stub / 'unhealthy-1.0.1').touch()

    result = install.run(YES='1')

    assert result.returncode != 0
    assert 'back on 1.0.0' in result.stderr and 'tesaiot-community-edition-20260101-000000' in result.stderr
    assert install.version() == '1.0.0'
    assert (install.stub / 'running').read_text().strip() == '1.0.0'
    assert not (install.work / '.git' / 'upgrade-state').exists()


def test_a_run_cut_off_goes_on_without_a_second_backup(install):
    (install.stub / 'cut').touch()

    first = install.run(YES='1')
    assert first.returncode != 0
    assert (install.work / '.git' / 'upgrade-state').exists()
    assert 'has not finished' in install.run('check').stdout

    second = install.run(script=install.work / '.git' / 'upgrade.sh', YES='1')

    assert second.returncode == 0, second.stdout + second.stderr
    assert 'Going on with the upgrade from 1.0.0 to 1.0.1' in second.stdout
    assert install.version() == '1.0.1' and made(install).count('backup') == 1


def test_a_new_major_version_is_not_taken_by_itself(install):
    release(install.origin, '2.0.0', [('DOMAIN', 'localhost')], 'two')

    result = install.run(YES='1')

    assert result.returncode == 0, result.stderr
    assert install.version() == '1.0.1'
    assert 'VERSION=v2.0.0' in result.stdout


def test_a_change_that_cannot_be_undone_is_said_first_and_not_undone(install):
    (install.origin / 'scripts' / 'upgrade-irreversible.txt').write_text('1.0.2 new database layout\n')
    release(install.origin, '1.0.2', [('DOMAIN', 'localhost')], 'newer')
    (install.stub / 'unhealthy-1.0.2').touch()

    result = install.run(YES='1')

    assert 'NOT undone by itself' in result.stdout
    assert result.returncode != 0 and 'Rolling back' in result.stderr
    assert install.version() == '1.0.2'


def test_a_step_that_stays_broken_goes_back_too(install):
    make = (install.stub / 'make').read_text().replace(
        'case "$1" in', 'if [ "$1" = secrets ] && [ "$version" = 1.0.1 ]; then exit 1; fi\ncase "$1" in')
    (install.stub / 'make').write_text(make)

    result = install.run(YES='1')

    assert result.returncode != 0 and 'back on 1.0.0' in result.stderr
    assert install.version() == '1.0.0'


def test_a_checkout_with_its_own_commits_is_refused(install):
    (install.work / 'mine.txt').write_text('mine\n')
    git(install.work, 'add', 'mine.txt')
    git(install.work, 'commit', '-qm', 'mine')

    result = install.run(YES='1')

    assert result.returncode != 0 and 'mine.txt' in result.stderr
    assert made(install) == []


def test_a_named_release_is_the_one_installed(install):
    release(install.origin, '2.0.0', [('DOMAIN', 'localhost')], 'two')

    result = install.run(VERSION='v2.0.0', YES='1')

    assert result.returncode == 0, result.stderr
    assert install.version() == '2.0.0'
