"""
The CEC remote listener, tested without a TV, a Pi or /dev/cec0.

The module is imported directly, so it is checked as the code that runs on the
box.
"""

import json
import os
import struct
import threading
import time

import pytest

from blissflixx import cec as cl_module


@pytest.fixture(scope="module")
def cl():
    return cl_module


DEVICES = """\
I: Bus=0019 Vendor=0000 Product=0000 Version=0000
N: Name="vc4-hdmi"
P: Phys=vc4-hdmi/input0
S: Sysfs=/devices/platform/soc/3f902000.hdmi/rc/rc0/input4
U: Uniq=
H: Handlers=kbd event4
B: PROP=20

N: Name="vc4-hdmi HDMI Jack"
P: Phys=ALSA
H: Handlers=event5
B: PROP=0
"""


class TestKeyMapping:
    @pytest.mark.parametrize(
        "code, action",
        [
            (200, "pause"),  # play
            (201, "pause"),  # pause
            (352, "pause"),  # select
            (105, "minus30"),  # left
            (106, "plus30"),  # right
            (103, "plus600"),  # up
            (108, "minus600"),  # down
        ],
    )
    def test_each_forwarded_key_maps_to_its_action(self, cl, code, action):
        assert cl.action_for(1, code, 1) == action

    def test_back_stops_the_film(self, cl):
        assert cl.action_for(1, 174, 1) == "stop"

    def test_a_key_release_does_nothing(self, cl):
        assert cl.action_for(1, 200, 0) is None

    def test_a_key_repeat_does_nothing(self, cl):
        assert cl.action_for(1, 200, 2) is None

    def test_an_unmapped_key_does_nothing(self, cl):
        """Colour keys and numbers are not mapped yet."""
        assert cl.action_for(1, 398, 1) is None
        assert cl.action_for(1, 2, 1) is None

    def test_a_non_key_event_does_nothing(self, cl):
        assert cl.action_for(2, 103, 1) is None

    def test_every_mapped_action_exists_in_the_player(self, cl):
        """Each action name must be one the player's control() understands."""
        known = {
            "pause",
            "resume",
            "stop",
            "plus30",
            "minus30",
            "plus600",
            "minus600",
            "volup",
            "voldown",
            "mute",
        }
        assert set(cl.ACTIONS.values()) <= known


class TestEventFormat:
    def test_the_layout_matches_the_platform(self, cl):
        """A 64-bit kernel uses 24-byte events; a 32-bit one uses 16."""
        assert cl.EVENT.size == struct.calcsize("@llHHi")
        assert cl.EVENT.size in (16, 24)

    def test_an_event_round_trips(self, cl):
        raw = cl.EVENT.pack(10, 20, 1, 352, 1)
        sec, usec, event_type, code, value = cl.EVENT.unpack(raw)
        assert (sec, usec, event_type, code, value) == (10, 20, 1, 352, 1)


class TestStopping:
    """
    Stopping is prompt, because every reboot and shutdown waits for it.

    The read used to block until a key arrived: Python restarted it after the
    signal handler ran, so systemd gave up after 90 seconds and killed the
    process. That was the "rebooting" screen that sat there for a minute and a
    half before anything happened.
    """

    def test_a_stop_request_ends_a_blocked_read(self, cl):
        read_end, write_end = os.pipe()
        stop = threading.Event()
        finished = []

        def reader():
            try:
                cl.read_keys("/proc/self/fd/%d" % read_end, 80, stop)
                finished.append(True)
            except Exception as exc:  # reported below, not swallowed
                finished.append(exc)

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        time.sleep(0.2)
        stop.set()
        thread.join(2)
        os.close(read_end)
        os.close(write_end)

        assert not thread.is_alive(), "read_keys is still blocked in the read"
        assert finished == [True], finished

    def test_a_wedged_cec_ctl_is_an_error_not_a_hang(self, cl, monkeypatch):
        def timeout(*args, **kwargs):
            raise cl.subprocess.TimeoutExpired("cec-ctl", 5)

        monkeypatch.setattr(cl.subprocess, "run", timeout)
        result = cl.cec("--playback")
        assert result.returncode == 1


class TestFindInputDevice:
    def test_finds_the_cec_remote_by_name(self, cl):
        assert cl.find_input_device(DEVICES) == "/dev/input/event4"

    def test_does_not_pick_the_audio_jack(self, cl):
        text = DEVICES.split("\n\n")[1]
        assert cl.find_input_device(text) is None

    def test_no_device_is_none(self, cl):
        assert cl.find_input_device("") is None


class TestPhysicalAddress:
    def test_reads_the_address_the_adapter_reports(self, cl):
        text = "\tPhysical Address           : 1.0.0.0\n"
        assert cl.physical_address(text) == "1.0.0.0"

    def test_an_unset_address_is_none(self, cl):
        assert cl.physical_address("\tPhysical Address : f.f.f.f\n") is None

    def test_missing_line_is_none(self, cl):
        assert cl.physical_address("nothing here") is None


class TestOptIn:
    def test_disabled_when_the_setting_is_missing(self, cl, tmp_path):
        assert cl.enabled(str(tmp_path / "cec.json")) is False

    def test_disabled_when_the_setting_is_false(self, cl, tmp_path):
        path = tmp_path / "cec.json"
        path.write_text(json.dumps({"enabled": False}))
        assert cl.enabled(str(path)) is False

    def test_enabled_when_the_setting_is_true(self, cl, tmp_path):
        path = tmp_path / "cec.json"
        path.write_text(json.dumps({"enabled": True}))
        assert cl.enabled(str(path)) is True

    def test_a_broken_file_is_disabled(self, cl, tmp_path):
        path = tmp_path / "cec.json"
        path.write_text("{not json")
        assert cl.enabled(str(path)) is False

    def test_main_exits_cleanly_when_off(self, cl, tmp_path):
        """Off means exit 0 at once, so the boot unit can stay installed."""
        assert cl.main(["--settings", str(tmp_path / "cec.json")]) == 0
