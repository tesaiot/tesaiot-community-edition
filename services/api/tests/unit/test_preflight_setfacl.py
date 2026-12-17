# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors
"""preflight-check.sh stops a non-root Linux install when setfacl is missing.

The script runs from a copy of scripts/ with a PATH that holds only stand-ins,
so the result does not depend on what the test machine has installed.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[4] / "scripts"
REAL_TOOLS = ("bash", "dirname", "df", "awk", "grep", "head", "sed", "tr")


def _stub(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(0o755)


def _preflight(tmp_path: Path, *, uid=1000, kernel="Linux", setfacl=False,
               os_release="ID=debian\n"):
    shutil.copytree(SCRIPTS, tmp_path / "scripts")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in REAL_TOOLS:
        real = shutil.which(tool)
        if real is None:
            pytest.skip(f"{tool} not available")
        (bin_dir / tool).symlink_to(real)
    for tool in ("docker", "openssl", "python3", "curl"):
        _stub(bin_dir, tool, "exit 0")
    _stub(bin_dir, "id", f"echo {uid}")
    _stub(bin_dir, "uname", f"echo {kernel}")
    if setfacl:
        _stub(bin_dir, "setfacl", "exit 0")
    release = tmp_path / "os-release"
    release.write_text(os_release)
    done = subprocess.run(
        [str(bin_dir / "bash"), str(tmp_path / "scripts" / "preflight-check.sh")],
        env={"PATH": str(bin_dir), "OS_RELEASE_FILE": str(release)},
        capture_output=True, text=True, timeout=60,
    )
    return done.returncode, done.stdout + done.stderr


@pytest.mark.parametrize("os_release, command", [
    ("ID=debian\n", "apt-get install -y acl"),
    ('ID=ubuntu\nID_LIKE=debian\n', "apt-get install -y acl"),
    ('ID="rocky"\nID_LIKE="rhel centos fedora"\n', "dnf install -y acl"),
    ("ID=arch\n", "pacman -S --noconfirm acl"),
    ('ID="opensuse-leap"\nID_LIKE="suse opensuse"\n', "zypper install -y acl"),
    ("ID=alpine\n", "apk add acl"),
    ("ID=something-else\n", "install the 'acl' package"),
])
def test_missing_setfacl_fails_with_the_distro_command(tmp_path, os_release, command):
    code, out = _preflight(tmp_path, os_release=os_release)
    assert code != 0
    assert "setfacl not installed" in out
    assert command in out


def test_setfacl_present_passes(tmp_path):
    code, out = _preflight(tmp_path, setfacl=True)
    assert code == 0, out
    assert "setfacl found" in out


def test_root_does_not_need_setfacl(tmp_path):
    code, out = _preflight(tmp_path, uid=0)
    assert code == 0, out
    assert "setfacl" not in out


def test_not_linux_does_not_need_setfacl(tmp_path):
    code, out = _preflight(tmp_path, kernel="Darwin")
    assert code == 0, out
    assert "setfacl" not in out
