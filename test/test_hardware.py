"""
The machine facts the player and the installer share.

The audio card is the one that fails silently when its name is wrong: the film
plays and there is no sound. These tests cover the three answers -- which cards
exist, which HDMI port has a screen, and what device to write -- against the
formats the kernel actually produces, because the boards that produce them
(Pi 4, Pi 5) are not the machine the tests run on.
"""

import os
import pathlib

import pytest

from blissflixx import hardware
from blissflixx.player.vlcproc import VlcProcess
from blissflixx.settings import load, save

ROOT = pathlib.Path(__file__).resolve().parents[1]

PIPE = "hdmi:CARD=vc4hdmi,DEV=0"

CARDS = """\
 0 [vc4hdmi        ]: vc4-hdmi - vc4-hdmi
                      vc4-hdmi
 1 [Headphones     ]: bcm2835 Headphones - bcm2835 Headphones
                      bcm2835 Headphones
"""

PI4_CARDS = """\
 0 [vc4hdmi0       ]: vc4-hdmi-0 - vc4-hdmi-0
                      vc4-hdmi-0
 1 [vc4hdmi1       ]: vc4-hdmi-1 - vc4-hdmi-1
                      vc4-hdmi-1
 2 [Headphones     ]: bcm2835 Headphones - bcm2835 Headphones
                      bcm2835 Headphones
"""

DESKTOP_CARDS = """\
 0 [PCH            ]: HDA-Intel - HDA Intel PCH
                      HDA Intel PCH at 0xf7f10000 irq 28
"""


def cards_file(tmp_path, text):
    path = tmp_path / "cards"
    path.write_text(text)
    return str(path)


def connector(tmp_path, port, state):
    path = tmp_path / "drm" / ("card1-HDMI-A-%d" % port) / "status"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(state + "\n")


class TestSoundCards:
    def test_reads_ids_and_descriptions(self, tmp_path):
        assert hardware.sound_cards(cards_file(tmp_path, CARDS)) == [
            ("vc4hdmi", "vc4-hdmi - vc4-hdmi"),
            ("Headphones", "bcm2835 Headphones - bcm2835 Headphones"),
        ]

    def test_reads_the_numbered_cards_of_a_two_port_pi(self, tmp_path):
        ids = [
            card_id
            for card_id, _ in hardware.sound_cards(cards_file(tmp_path, PI4_CARDS))
        ]
        assert ids == ["vc4hdmi0", "vc4hdmi1", "Headphones"]

    def test_no_proc_entry_is_an_empty_list(self, tmp_path):
        assert hardware.sound_cards(str(tmp_path / "absent")) == []


class TestHdmiConnectors:
    def test_reads_each_port_and_its_state(self, tmp_path):
        connector(tmp_path, 1, "connected")
        connector(tmp_path, 2, "disconnected")
        assert hardware.hdmi_connectors(str(tmp_path / "drm")) == [
            (1, "connected"),
            (2, "disconnected"),
        ]

    def test_other_connectors_are_not_hdmi(self, tmp_path):
        connector(tmp_path, 1, "connected")
        dsi = tmp_path / "drm" / "card1-DSI-1" / "status"
        dsi.parent.mkdir(parents=True)
        dsi.write_text("connected\n")
        assert hardware.hdmi_connectors(str(tmp_path / "drm")) == [(1, "connected")]

    def test_no_drm_is_an_empty_list(self, tmp_path):
        assert hardware.hdmi_connectors(str(tmp_path / "absent")) == []


class TestResolveAudioDevice:
    PI3 = [("vc4hdmi", "vc4-hdmi - vc4-hdmi")]
    PI4 = [
        ("vc4hdmi0", "vc4-hdmi-0 - vc4-hdmi-0"),
        ("vc4hdmi1", "vc4-hdmi-1 - vc4-hdmi-1"),
    ]
    DESKTOP = [("PCH", "HDA-Intel - HDA Intel PCH")]

    def test_a_card_that_is_present_is_left_alone(self):
        assert hardware.resolve_audio_device(PIPE, self.PI3) == PIPE

    def test_the_pi_4_default_names_a_card_that_is_not_there(self):
        # The case this exists for: a fresh Pi 4, no settings file, and the
        # default "vc4hdmi" which only the single-port boards have.
        assert (
            hardware.resolve_audio_device(PIPE, self.PI4) == "hdmi:CARD=vc4hdmi0,DEV=0"
        )

    def test_only_the_card_name_changes(self):
        assert (
            hardware.resolve_audio_device("plughw:CARD=vc4hdmi,DEV=3", self.PI4)
            == "plughw:CARD=vc4hdmi0,DEV=3"
        )

    def test_a_device_without_a_card_name_is_untouched(self):
        assert hardware.resolve_audio_device("default", self.PI4) == "default"

    def test_a_desktop_card_is_untouched(self):
        assert (
            hardware.resolve_audio_device("plughw:CARD=PCH,DEV=0", self.DESKTOP)
            == "plughw:CARD=PCH,DEV=0"
        )

    def test_a_missing_card_with_no_pi_hdmi_to_swap_in_is_untouched(self):
        assert (
            hardware.resolve_audio_device("plughw:CARD=USB,DEV=0", self.DESKTOP)
            == "plughw:CARD=USB,DEV=0"
        )


class TestDetectAudioDevice:
    PI3 = [("vc4hdmi", "vc4-hdmi - vc4-hdmi")]
    PI4 = [
        ("vc4hdmi0", "vc4-hdmi-0 - vc4-hdmi-0"),
        ("vc4hdmi1", "vc4-hdmi-1 - vc4-hdmi-1"),
    ]

    def test_a_pi_3_single_unnumbered_card(self):
        assert hardware.detect_audio_device(self.PI3, [(1, "connected")]) == PIPE

    def test_the_first_port_is_the_first_card(self):
        assert (
            hardware.detect_audio_device(
                self.PI4, [(1, "connected"), (2, "disconnected")]
            )
            == "hdmi:CARD=vc4hdmi0,DEV=0"
        )

    def test_the_second_port_is_the_second_card(self):
        assert (
            hardware.detect_audio_device(
                self.PI4, [(1, "disconnected"), (2, "connected")]
            )
            == "hdmi:CARD=vc4hdmi1,DEV=0"
        )

    def test_both_connected_prefers_the_first_port(self):
        assert (
            hardware.detect_audio_device(self.PI4, [(1, "connected"), (2, "connected")])
            == "hdmi:CARD=vc4hdmi0,DEV=0"
        )

    def test_nothing_connected_on_a_two_port_board_is_no_guess(self):
        # Two cards, no screen: either answer is a coin toss, and a written
        # guess would be kept forever. The player decides when the TV is on.
        assert (
            hardware.detect_audio_device(
                self.PI4, [(1, "disconnected"), (2, "disconnected")]
            )
            is None
        )

    def test_nothing_connected_on_a_single_card_board_still_has_one_answer(self):
        assert hardware.detect_audio_device(self.PI3, [(1, "disconnected")]) == PIPE

    def test_a_desktop_has_no_pi_hdmi_card(self):
        desktop = [("PCH", "HDA-Intel - HDA Intel PCH")]
        assert hardware.detect_audio_device(desktop, [(1, "connected")]) is None


class TestApplyAudioDefault:
    def test_writes_the_detected_card_when_no_file_exists(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            hardware, "detect_audio_device", lambda: "hdmi:CARD=vc4hdmi0,DEV=0"
        )
        sentence = hardware.apply_audio_default()
        assert "hdmi:CARD=vc4hdmi0,DEV=0" in sentence
        assert load("player-vlc") == {"audio_device": "hdmi:CARD=vc4hdmi0,DEV=0"}

    def test_never_overrules_a_file_that_is_already_there(self, tmp_path, monkeypatch):
        save("player-vlc", {"audio_device": "hdmi:CARD=mine,DEV=0"})
        monkeypatch.setattr(
            hardware,
            "detect_audio_device",
            lambda: pytest.fail("detection must not run when a file exists"),
        )
        sentence = hardware.apply_audio_default()
        assert "already sets it" in sentence
        assert load("player-vlc") == {"audio_device": "hdmi:CARD=mine,DEV=0"}

    def test_no_connector_writes_nothing(self, tmp_path, monkeypatch):
        monkeypatch.setattr(hardware, "detect_audio_device", lambda: None)
        sentence = hardware.apply_audio_default()
        assert "no connected HDMI connector" in sentence
        assert not os.path.exists(
            os.path.join(str(tmp_path / "settings"), "player-vlc")
        )


class TestMain:
    def test_audio_device_prints_one_line(self, monkeypatch, capsys):
        monkeypatch.setattr(
            hardware, "detect_audio_device", lambda: "hdmi:CARD=vc4hdmi,DEV=0"
        )
        assert hardware.main(["audio-device"]) == 0
        assert capsys.readouterr().out == "hdmi:CARD=vc4hdmi,DEV=0\n"

    def test_no_device_is_a_status_not_text(self, monkeypatch, capsys):
        monkeypatch.setattr(hardware, "detect_audio_device", lambda: None)
        assert hardware.main(["audio-device"]) == 1
        assert capsys.readouterr().out == ""

    def test_audio_default_prints_what_it_did(self, monkeypatch, capsys):
        monkeypatch.setattr(
            hardware, "apply_audio_default", lambda: "  audio device: here"
        )
        assert hardware.main(["audio-default"]) == 0
        assert capsys.readouterr().out == "  audio device: here\n"

    def test_a_failed_write_is_reported_and_exits_nonzero(self, monkeypatch, capsys):
        def broken():
            raise OSError("read-only file system")

        monkeypatch.setattr(hardware, "apply_audio_default", broken)
        assert hardware.main(["audio-default"]) == 1
        assert "read-only file system" in capsys.readouterr().err

    def test_an_unknown_argument_is_refused(self, capsys):
        assert hardware.main(["whatever"]) == 2
        assert "usage" in capsys.readouterr().err


class TestThePlayerUsesIt:
    def test_a_pi_4_default_gets_the_card_that_is_there(self, settings, monkeypatch):
        monkeypatch.setattr(
            hardware,
            "sound_cards",
            lambda path=hardware.CARDS_PATH: [
                ("vc4hdmi0", "vc4-hdmi-0 - vc4-hdmi-0"),
                ("vc4hdmi1", "vc4-hdmi-1 - vc4-hdmi-1"),
            ],
        )
        proc = VlcProcess.from_settings()
        assert proc.opt("audio_device") == "hdmi:CARD=vc4hdmi0,DEV=0"

    def test_an_operator_choice_that_is_present_is_kept(self, settings, monkeypatch):
        save("player-vlc", {"audio_device": "plughw:CARD=Headphones,DEV=0"})
        monkeypatch.setattr(
            hardware,
            "sound_cards",
            lambda path=hardware.CARDS_PATH: [
                ("Headphones", "bcm2835 Headphones - bcm2835 Headphones"),
                ("vc4hdmi0", "vc4-hdmi-0 - vc4-hdmi-0"),
            ],
        )
        proc = VlcProcess.from_settings()
        assert proc.opt("audio_device") == "plughw:CARD=Headphones,DEV=0"


class TestTheInstallerRecordsIt:
    def test_the_installer_asks_to_write_the_detected_card(self):
        install = (ROOT / "configure.sh").read_text()
        assert "blissflixx.hardware audio-default" in install
        # As the person the install is for, not root: the file is theirs.
        assert 'sudo -u "$BF_USER" ./virtualenv/bin/python -m' in install
