"""
Taking the installer's files back off a machine.

-uninstall used to remove three units and leave the CEC unit, the polkit rule,
the sudo grant and the restart helper behind. It also sat at the end of the
install block, so `./configure.sh -uninstall` installed everything first and
removed the units afterwards. Both are checked here: the file removal against a
scratch tree (never /etc), and the script's own structure.
"""

import os
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
HELPER = ROOT / "configure_uninstall.sh"
INSTALLER = ROOT / "configure.sh"

UNITS = (
    "blissflixx.service",
    "blissflixx-cec.service",
    "blankscreen.service",
    "rejoin.service",
)
HELPERS = (
    "blissflixx-restart",
    "blissflixx-reboot",
    "blissflixx-halt",
)


def _tree(tmp_path, cmdline="console=tty1 rootwait\n"):
    """What an installed box has under /etc and /usr/local/sbin."""
    units = tmp_path / "units"
    polkit = tmp_path / "polkit"
    sudoers = tmp_path / "sudoers"
    sbin = tmp_path / "sbin"
    for directory in (units, polkit, sudoers, sbin):
        directory.mkdir()
    for unit in UNITS:
        (units / unit).write_text("[Unit]\n")
    (units / "unrelated.service").write_text("[Unit]\n")
    (polkit / "99-blissflixx-power.rules").write_text("// rule\n")
    (polkit / "50-default.rules").write_text("// theirs\n")
    (sudoers / "blissflixx").write_text("diego ALL=(root) NOPASSWD: ...\n")
    (sudoers / "other").write_text("someone else\n")
    for helper in HELPERS:
        (sbin / helper).write_text("#!/bin/sh\n")
    (sbin / "unrelated-tool").write_text("#!/bin/sh\n")
    boot = tmp_path / "cmdline.txt"
    boot.write_text(cmdline)
    return {
        "units": units,
        "polkit": polkit,
        "sudoers": sudoers,
        "sbin": sbin,
        "cmdline": boot,
        "calls": tmp_path / "systemctl.log",
    }


def _uninstall(tmp_path, cmdline=True, tree=None):
    if tree is None:
        tree = _tree(tmp_path, cmdline="console=tty1 rootwait\n" if cmdline else "")
    systemctl = tmp_path / "systemctl"
    systemctl.write_text(
        '#!/bin/sh\nprintf \'%s\\n\' "$*" >> "' + str(tree["calls"]) + '"\n'
    )
    systemctl.chmod(0o755)
    env = os.environ.copy()
    env.update(
        BF_UNIT_DIR=str(tree["units"]),
        BF_POLKIT_DIR=str(tree["polkit"]),
        BF_SUDOERS_DIR=str(tree["sudoers"]),
        BF_SBIN_DIR=str(tree["sbin"]),
        BF_SYSTEMCTL=str(systemctl),
    )
    boot = str(tree["cmdline"]) if cmdline else ""
    return subprocess.run(
        ["bash", "-c", '. "$1"; bf_uninstall "$2"', "bash", str(HELPER), boot],
        capture_output=True,
        text=True,
        env=env,
    )


class TestEverythingTheInstallerWrote:
    def test_the_optional_units_are_removed_too(self, tmp_path):
        tree = _tree(tmp_path)
        answer = _uninstall(tmp_path, tree=tree)
        assert answer.returncode == 0, answer.stderr
        for unit in UNITS:
            assert not (tree["units"] / unit).exists(), unit
        assert (tree["units"] / "unrelated.service").exists()

    def test_the_polkit_rule_and_sudo_grant_are_removed(self, tmp_path):
        tree = _tree(tmp_path)
        _uninstall(tmp_path, tree=tree)
        assert not (tree["polkit"] / "99-blissflixx-power.rules").exists()
        assert not (tree["sudoers"] / "blissflixx").exists()
        assert (tree["polkit"] / "50-default.rules").exists()
        assert (tree["sudoers"] / "other").exists()

    def test_every_helper_in_sbin_is_removed(self, tmp_path):
        tree = _tree(tmp_path)
        _uninstall(tmp_path, tree=tree)
        for helper in HELPERS:
            assert not (tree["sbin"] / helper).exists(), helper
        assert (tree["sbin"] / "unrelated-tool").exists()

    def test_polkit_is_reloaded_or_the_power_buttons_stay_allowed(self, tmp_path):
        tree = _tree(tmp_path)
        _uninstall(tmp_path, tree=tree)
        calls = tree["calls"].read_text()
        assert "daemon-reload" in calls
        assert "reload polkit" in calls

    def test_each_unit_is_stopped_before_it_is_removed(self, tmp_path):
        tree = _tree(tmp_path)
        _uninstall(tmp_path, tree=tree)
        calls = tree["calls"].read_text().splitlines()
        assert "stop blissflixx.service" in calls
        assert "disable blissflixx-cec.service" in calls
        assert "stop rejoin.service" in calls

    def test_the_summary_says_what_was_left_alone(self, tmp_path):
        answer = _uninstall(tmp_path)
        assert "system files are removed" in answer.stdout
        assert "checkout" in answer.stdout
        assert "packages are untouched" in answer.stdout

    def test_a_file_that_could_not_be_removed_is_not_a_success(self, tmp_path):
        tree = _tree(tmp_path)
        (tree["sbin"] / "blissflixx-halt").unlink()
        (tree["sbin"] / "blissflixx-halt").mkdir()  # rm -f cannot remove a dir
        answer = _uninstall(tmp_path, tree=tree)
        assert answer.returncode == 1
        assert "could not be removed" in answer.stderr
        assert "system files are removed" not in answer.stdout


class TestConsoleblank:
    def test_it_is_reported_but_not_rewritten(self, tmp_path):
        tree = _tree(tmp_path, cmdline="console=tty1 rootwait consoleblank=5\n")
        before = tree["cmdline"].read_text()
        answer = _uninstall(tmp_path, tree=tree)
        assert "consoleblank= is still set" in answer.stdout
        assert str(tree["cmdline"]) in answer.stdout
        assert "To undo it" in answer.stdout
        assert "word from the single line" in answer.stdout
        assert tree["cmdline"].read_text() == before

    def test_nothing_is_said_when_it_is_not_there(self, tmp_path):
        tree = _tree(tmp_path, cmdline="console=tty1 rootwait\n")
        answer = _uninstall(tmp_path, tree=tree)
        assert "consoleblank" not in answer.stdout

    def test_a_machine_with_no_boot_cmdline_is_not_an_error(self, tmp_path):
        answer = _uninstall(tmp_path, cmdline=False)
        assert answer.returncode == 0
        assert "Traceback" not in answer.stderr


class TestTheScriptUsesIt:
    def test_uninstall_is_its_own_mode_not_an_install_then_a_removal(self):
        source = INSTALLER.read_text()
        assert "configure_uninstall.sh" in source
        assert 'bf_uninstall "$(bf_cmdline_file || true)"' in source
        # It runs and exits before the install block, rather than after it.
        removal = source.index("bf_uninstall")
        assert removal < source.index("Updating package lists")
        assert source.index("exit 0", removal) < source.index("Updating package lists")

    def test_the_help_says_system_files(self):
        answer = subprocess.run(
            ["bash", str(INSTALLER), "--help"], capture_output=True, text=True
        )
        assert "services and system files" in answer.stdout

    def test_both_scripts_parse(self):
        for script in (INSTALLER, HELPER):
            answer = subprocess.run(
                ["bash", "-n", str(script)], capture_output=True, text=True
            )
            assert answer.returncode == 0, answer.stderr
