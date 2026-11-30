"""
The installer's preflight gate.

It answers one question before anything is installed: can this machine run
BlissFlixx at all? The answer is checked here against fixtures, because the
machines that must be refused -- an ARMv6 Pi, a Bookworm box -- are not the
machine the tests run on, and a real Pi 4 or 5 is not available to check the
one that must be allowed.

The gate itself is a sourced function, so these tests run it directly; the
installer calls it once, after the root check, and is asserted to do so below.
"""

import os
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
HELPER = ROOT / "configure_preflight.sh"
INSTALLER = ROOT / "configure.sh"

TRIXIE = """\
PRETTY_NAME="Raspbian GNU/Linux 13 (trixie)"
NAME="Raspbian GNU/Linux"
VERSION_ID="13"
VERSION="13 (trixie)"
VERSION_CODENAME=trixie
ID=raspbian
ID_LIKE=debian
"""

BOOKWORM = """\
PRETTY_NAME="Raspbian GNU/Linux 12 (bookworm)"
NAME="Raspbian GNU/Linux"
VERSION_ID="12"
VERSION="12 (bookworm)"
VERSION_CODENAME=bookworm
ID=raspbian
ID_LIKE=debian
"""


def _gate(tmp_path, arch, os_release=TRIXIE, model=None):
    """Run preflight_gate with a made-up uname and os-release."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    uname = bindir / "uname"
    uname.write_text("#!/bin/sh\necho %s\n" % arch)
    uname.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = "%s:%s" % (bindir, env["PATH"])

    if os_release is None:
        env["PREFLIGHT_OS_RELEASE"] = str(tmp_path / "no-os-release")
    else:
        path = tmp_path / "os-release"
        path.write_text(os_release)
        env["PREFLIGHT_OS_RELEASE"] = str(path)

    # A Pi writes its model with a trailing NUL, so the fixture does too.
    if model is None:
        env["PREFLIGHT_MODEL"] = str(tmp_path / "no-model")
    else:
        path = tmp_path / "model"
        path.write_bytes(model.encode() + b"\0")
        env["PREFLIGHT_MODEL"] = str(path)

    return subprocess.run(
        ["bash", "-c", '. "$1"; preflight_gate', "bash", str(HELPER)],
        capture_output=True,
        text=True,
        env=env,
    )


class TestSupportedMachine:
    def test_trixie_on_a_pi_3_is_accepted(self, tmp_path):
        answer = _gate(
            tmp_path, "armv7l", model="Raspberry Pi 3 Model B Rev 1.2"
        )
        assert answer.returncode == 0, answer.stderr
        assert "Machine: Raspberry Pi 3 Model B Rev 1.2 (armv7l)" in answer.stdout
        assert "System:  Raspbian GNU/Linux 13 (trixie)" in answer.stdout

    def test_trixie_on_64_bit_is_accepted(self, tmp_path):
        answer = _gate(
            tmp_path, "aarch64", model="Raspberry Pi 4 Model B Rev 1.5"
        )
        assert answer.returncode == 0, answer.stderr
        assert "Raspberry Pi 4 Model B Rev 1.5 (aarch64)" in answer.stdout

    def test_the_version_number_is_enough_without_a_codename(self, tmp_path):
        # images do not all carry VERSION_CODENAME, and "13" is the release
        answer = _gate(
            tmp_path,
            "armv7l",
            os_release="PRETTY_NAME=\"Raspberry Pi OS\"\nVERSION_ID=\"13\"\n",
        )
        assert answer.returncode == 0, answer.stderr

    def test_a_board_without_a_model_is_still_named(self, tmp_path):
        answer = _gate(tmp_path, "armv7l")
        assert answer.returncode == 0, answer.stderr
        assert "Machine: armv7l (no board model)" in answer.stdout


class TestRefusals:
    def test_armv6_is_refused_before_anything_is_installed(self, tmp_path):
        answer = _gate(tmp_path, "armv6l")
        assert answer.returncode != 0
        assert "Raspberry Pi 3 or later" in answer.stderr
        assert "ARMv6" in answer.stderr
        # Nothing was reported as installed: the refusal is the whole output.
        assert answer.stdout == ""

    def test_bookworm_is_refused_and_named(self, tmp_path):
        answer = _gate(tmp_path, "armv7l", os_release=BOOKWORM)
        assert answer.returncode != 0
        assert "requires Raspberry Pi OS 13 (trixie)" in answer.stderr
        assert "Raspbian GNU/Linux 12 (bookworm)" in answer.stderr
        assert answer.stdout == ""

    def test_bookworm_on_64_bit_is_refused_too(self, tmp_path):
        answer = _gate(tmp_path, "aarch64", os_release=BOOKWORM)
        assert answer.returncode != 0
        assert "requires Raspberry Pi OS 13 (trixie)" in answer.stderr

    def test_a_missing_os_release_is_not_mistaken_for_a_supported_one(
        self, tmp_path
    ):
        answer = _gate(tmp_path, "armv7l", os_release=None)
        assert answer.returncode != 0
        assert "could not be read" in answer.stderr

    def test_an_unknown_architecture_is_named(self, tmp_path):
        answer = _gate(tmp_path, "riscv64")
        assert answer.returncode != 0
        assert "This machine reports riscv64" in answer.stderr


class TestDevelopmentMachine:
    def test_x86_64_is_allowed_without_trixie(self, tmp_path):
        # The project is developed on a desktop distribution, not on the Pi
        # image, and the tests themselves run there.
        answer = _gate(
            tmp_path,
            "x86_64",
            os_release=(
                'PRETTY_NAME="Ubuntu 24.04.5 LTS"\n'
                'VERSION_ID="24.04"\n'
                "VERSION_CODENAME=noble\n"
            ),
        )
        assert answer.returncode == 0, answer.stderr
        assert "Machine: x86_64 development machine" in answer.stdout
        assert "System:  Ubuntu 24.04.5 LTS" in answer.stdout

    def test_x86_64_is_told_what_it_is_missing(self, tmp_path):
        answer = _gate(tmp_path, "x86_64")
        assert answer.returncode == 0, answer.stderr
        assert "KMS/drm_vout" in answer.stdout
        assert "release build" in answer.stdout


class TestTheInstallerUsesIt:
    def test_the_gate_is_sourced_and_called_before_installing(self):
        source = INSTALLER.read_text()
        assert 'configure_preflight.sh' in source
        # -uninstall must not be gated; an install must be.
        assert 'preflight_gate || exit 1' in source
        assert source.index("preflight_gate || exit 1") < source.index(
            "Updating package lists"
        )

    def test_both_scripts_parse(self):
        for script in (INSTALLER, HELPER):
            answer = subprocess.run(
                ["bash", "-n", str(script)], capture_output=True, text=True
            )
            assert answer.returncode == 0, answer.stderr
