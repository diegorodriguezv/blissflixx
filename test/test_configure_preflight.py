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


def _run(
    tmp_path,
    function,
    arch="armv7l",
    os_release=TRIXIE,
    model=None,
    extra_env=None,
    cwd=None,
):
    """Run one preflight function with a made-up machine."""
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

    if extra_env:
        env.update(extra_env)

    return subprocess.run(
        ["bash", "-c", '. "$1"; "$2"', "bash", str(HELPER), function],
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
    )


def _gate(tmp_path, arch, os_release=TRIXIE, model=None):
    return _run(tmp_path, "preflight_gate", arch, os_release, model)


class TestSupportedMachine:
    def test_trixie_on_a_pi_3_is_accepted(self, tmp_path):
        answer = _gate(tmp_path, "armv7l", model="Raspberry Pi 3 Model B Rev 1.2")
        assert answer.returncode == 0, answer.stderr
        assert "Machine: Raspberry Pi 3 Model B Rev 1.2 (armv7l)" in answer.stdout
        assert "System:  Raspbian GNU/Linux 13 (trixie)" in answer.stdout

    def test_trixie_on_64_bit_is_accepted(self, tmp_path):
        answer = _gate(tmp_path, "aarch64", model="Raspberry Pi 4 Model B Rev 1.5")
        assert answer.returncode == 0, answer.stderr
        assert "Raspberry Pi 4 Model B Rev 1.5 (aarch64)" in answer.stdout

    def test_the_version_number_is_enough_without_a_codename(self, tmp_path):
        # images do not all carry VERSION_CODENAME, and "13" is the release
        answer = _gate(
            tmp_path,
            "armv7l",
            os_release='PRETTY_NAME="Raspberry Pi OS"\nVERSION_ID="13"\n',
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

    def test_a_missing_os_release_is_not_mistaken_for_a_supported_one(self, tmp_path):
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
        assert "configure_preflight.sh" in source
        # -uninstall must not be gated; an install must be.
        assert "preflight_gate || exit 1" in source
        assert source.index("preflight_gate || exit 1") < source.index(
            "Updating package lists"
        )

    def test_both_scripts_parse(self):
        for script in (INSTALLER, HELPER):
            answer = subprocess.run(
                ["bash", "-n", str(script)], capture_output=True, text=True
            )
            assert answer.returncode == 0, answer.stderr


PI3 = "Raspberry Pi 3 Model B Rev 1.2"
PI5 = "Raspberry Pi 5 Model B Rev 1.0"


def _tree(
    tmp_path,
    cma_kb=None,
    cma_free_kb=174500,
    connectors=(),
    config="",
    cmdline="",
    cec=False,
    cards="",
):
    """A fake /proc, /sys, /boot and /dev, as the checks read them."""
    root = tmp_path / "root"
    if cma_kb is not None:
        meminfo = root / "proc" / "meminfo"
        meminfo.parent.mkdir(parents=True, exist_ok=True)
        meminfo.write_text(
            "MemTotal:         926764 kB\n"
            "CmaTotal:         %d kB\n"
            "CmaFree:          %d kB\n" % (cma_kb, cma_free_kb)
        )
    if cards:
        asound = root / "proc" / "asound" / "cards"
        asound.parent.mkdir(parents=True, exist_ok=True)
        asound.write_text(cards)
    for port, state in connectors:
        status = root / ("sys/class/drm/card1-HDMI-A-%d/status" % port)
        status.parent.mkdir(parents=True, exist_ok=True)
        status.write_text(state + "\n")
    boot = root / "boot" / "firmware"
    boot.mkdir(parents=True, exist_ok=True)
    (boot / "config.txt").write_text(config)
    (boot / "cmdline.txt").write_text(cmdline)
    if cec:
        (root / "dev").mkdir(parents=True, exist_ok=True)
        (root / "dev" / "cec0").write_text("")
    return root


def _advice(tmp_path, function, model=PI3, **tree):
    root = _tree(tmp_path, **tree)
    return _run(
        tmp_path,
        function,
        model=model,
        extra_env={"PREFLIGHT_ROOT": str(root)},
    )


class TestDisplayAdvice:
    def test_a_connected_connector_is_named(self, tmp_path):
        answer = _advice(tmp_path, "preflight_display", connectors=[(1, "connected")])
        assert answer.returncode == 0
        assert "Display: HDMI-A-1 connected" in answer.stdout
        assert "dtoverlay" not in answer.stdout

    def test_a_television_that_is_off_is_still_a_connector(self, tmp_path):
        # KMS exposes the connector whether or not a screen is on it.
        answer = _advice(
            tmp_path, "preflight_display", connectors=[(1, "disconnected")]
        )
        assert "Display: HDMI-A-1 disconnected" in answer.stdout
        assert "dtoverlay" not in answer.stdout

    def test_no_connector_prints_the_exact_line_to_add(self, tmp_path):
        answer = _advice(tmp_path, "preflight_display")
        assert "no KMS HDMI connector" in answer.stdout
        assert "dtoverlay=vc4-kms-v3d" in answer.stdout
        assert "config.txt" in answer.stdout
        # Printed, never written: the check does not touch the file.
        assert (tmp_path / "root/boot/firmware/config.txt").read_text() == ""

    def test_a_pi_5_gets_its_own_overlay_name(self, tmp_path):
        answer = _advice(tmp_path, "preflight_display", model=PI5)
        assert "dtoverlay=vc4-kms-v3d-pi5" in answer.stdout

    def test_an_overlay_already_configured_is_not_advised_again(self, tmp_path):
        answer = _advice(
            tmp_path,
            "preflight_display",
            config="dtoverlay=vc4-kms-v3d\nmax_framebuffers=2\n",
        )
        assert "although vc4-kms-v3d is configured" in answer.stdout
        assert "does not need adding again" in answer.stdout
        assert "Add this line" not in answer.stdout

    def test_a_development_machine_is_not_sent_to_a_pi_config(self, tmp_path):
        answer = _advice(tmp_path, "preflight_display", model=None)
        assert answer.returncode == 0
        assert answer.stdout == ""


class TestCmaAdvice:
    def test_the_tested_pool_is_left_alone(self, tmp_path):
        answer = _advice(tmp_path, "preflight_cma", cma_kb=262144)
        assert answer.returncode == 0
        assert answer.stdout == ""

    def test_a_larger_pool_is_left_alone(self, tmp_path):
        # rpitv reserves 384 MB, the other test Pi 256 MB.
        assert _advice(tmp_path, "preflight_cma", cma_kb=393216).stdout == ""

    def test_a_small_pool_names_the_size_and_the_line(self, tmp_path):
        answer = _advice(tmp_path, "preflight_cma", cma_kb=65536)
        assert "CMA: 64 MB" in answer.stdout
        assert "cma=256M" in answer.stdout
        assert "not as a full disk" in answer.stdout
        assert "cmdline.txt" in answer.stdout

    def test_a_pool_already_configured_is_not_raised_twice(self, tmp_path):
        answer = _advice(
            tmp_path,
            "preflight_cma",
            cma_kb=65536,
            cmdline="console=tty1 rootwait cma=64M\n",
        )
        assert "already set" in answer.stdout
        assert "append cma=256M" not in answer.stdout

    def test_no_cma_in_meminfo_says_nothing(self, tmp_path):
        # A kernel without CMA, such as the development machine's.
        assert _advice(tmp_path, "preflight_cma").stdout == ""

    def test_the_advice_is_not_given_on_a_development_machine(self, tmp_path):
        answer = _advice(tmp_path, "preflight_cma", model=None, cma_kb=65536)
        assert answer.stdout == ""


class TestCecAdvice:
    def test_a_cec_device_is_named(self, tmp_path):
        answer = _advice(tmp_path, "preflight_cec", cec=True)
        assert "CEC: " in answer.stdout
        assert "cec0 present" in answer.stdout

    def test_no_cec_device_is_reported_as_optional(self, tmp_path):
        answer = _advice(tmp_path, "preflight_cec")
        assert "no /dev/cec device" in answer.stdout
        assert "optional" in answer.stdout

    def test_a_development_machine_has_no_pi_cec_to_report(self, tmp_path):
        assert _advice(tmp_path, "preflight_cec", model=None, cec=True).stdout == ""


class TestTheInstallerPrintsTheAdvice:
    def test_all_three_run_after_the_gate_and_before_installing(self):
        source = INSTALLER.read_text()
        gate = source.index("preflight_gate || exit 1")
        for function in ("preflight_display", "preflight_cma", "preflight_cec"):
            assert source.count(function) >= 1
            assert (
                gate < source.index(function) < source.index("Updating package lists")
            )


CARDS = """\
 0 [vc4hdmi        ]: vc4-hdmi - vc4-hdmi
                      vc4-hdmi
 1 [Headphones     ]: bcm2835 Headphones - bcm2835 Headphones
                      bcm2835 Headphones
"""


def _fake_player(tmp_path):
    """A player whose effective config and VLC version are known."""
    vlc = tmp_path / "fakevlc"
    vlc.write_text('#!/bin/sh\necho "VLC media player 9.9.9 Test"\n')
    vlc.chmod(0o755)
    python = tmp_path / "fakepython"
    python.write_text(
        "#!/bin/sh\n"
        'echo "' + str(vlc) + '"\n'
        "echo hdmi:CARD=vc4hdmi1,DEV=0\n"
        "echo drm_vout\n"
        "echo vc4\n"
        "echo Up to 720p\n"
    )
    python.chmod(0o755)
    return python


def _report(tmp_path, model=PI3, os_release=TRIXIE, venv=None, **tree):
    python = venv if venv is not None else _fake_player(tmp_path)
    root = _tree(tmp_path, **tree)
    return _run(
        tmp_path,
        "preflight_report",
        os_release=os_release,
        model=model,
        extra_env={
            "PREFLIGHT_ROOT": str(root),
            "PREFLIGHT_VENV_PYTHON": str(python),
        },
        cwd=str(tmp_path),
    )


class TestTheReport:
    def test_a_pi_3_report_names_every_fact(self, tmp_path):
        answer = _report(
            tmp_path,
            cma_kb=262144,
            connectors=[(1, "connected")],
            cec=True,
            cards=CARDS,
        )
        assert answer.returncode == 0, answer.stderr
        assert "BlissFlixx hardware check" in answer.stdout
        assert "Machine: Raspberry Pi 3 Model B Rev 1.2 (armv7l)" in answer.stdout
        assert "Memory:  905 MB total, CMA 256 MB (170 MB free)" in answer.stdout
        assert "Display: HDMI-A-1 connected" in answer.stdout
        assert "Sound:   vc4hdmi, Headphones" in answer.stdout
        assert "CEC: " in answer.stdout and "cec0 present" in answer.stdout
        assert "Disk:    " in answer.stdout and " free at " in answer.stdout
        assert "Player:  VLC media player 9.9.9 Test" in answer.stdout
        assert "Audio:   hdmi:CARD=vc4hdmi1,DEV=0 (built-in defaults)" in answer.stdout
        assert "Video:   drm_vout via vc4" in answer.stdout
        assert "Quality: Up to 720p" in answer.stdout

    def test_memory_without_a_cma_pool_says_just_memory(self, tmp_path):
        answer = _report(tmp_path, cma_kb=0)
        assert "Memory:  905 MB total\n" in answer.stdout

    def test_a_small_pool_gets_its_advice_in_the_report(self, tmp_path):
        answer = _report(tmp_path, cma_kb=65536)
        assert "CMA: 64 MB" in answer.stdout
        assert "cma=256M" in answer.stdout

    def test_no_connector_makes_the_check_fail(self, tmp_path):
        answer = _report(tmp_path, cma_kb=262144)
        assert answer.returncode == 1
        assert "no KMS HDMI connector" in answer.stdout

    def test_an_unsupported_system_is_refused(self, tmp_path):
        answer = _report(tmp_path, os_release=BOOKWORM)
        assert answer.returncode == 1
        assert "requires Raspberry Pi OS 13 (trixie)" in answer.stderr

    def test_no_alsa_cards_is_said_rather_than_omitted(self, tmp_path):
        answer = _report(tmp_path)
        assert "Sound:   no ALSA cards" in answer.stdout

    def test_an_uninstalled_player_is_reported_not_guessed(self, tmp_path):
        answer = _report(tmp_path, venv=str(tmp_path / "no-such-python"))
        assert "Player:  not installed yet" in answer.stdout
        assert "Audio:" not in answer.stdout
        assert "Quality:" not in answer.stdout


def _script(*args):
    return subprocess.run(
        ["bash", str(INSTALLER), *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )


class TestTheCommand:
    def test_check_runs_without_root_and_changes_nothing(self):
        answer = _script("--check")
        assert answer.returncode == 0, answer.stderr
        assert "BlissFlixx hardware check" in answer.stdout
        assert "must be run using sudo" not in answer.stdout
        # This runs on whatever box the suite is on, so only the shape of the
        # report is asserted, not the development host's name.
        assert "  Machine: " in answer.stdout
        assert "  System:  " in answer.stdout
        assert "  Player:  " in answer.stdout

    def test_check_refuses_to_share_the_command_line(self):
        answer = _script("--check", "-uninstall")
        assert answer.returncode == 2
        assert "Use --check on its own" in answer.stderr

    def test_the_help_lists_it(self):
        assert "--check" in _script("--help").stdout
