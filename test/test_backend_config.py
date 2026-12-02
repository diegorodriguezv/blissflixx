"""
VLC configuration.

VLC declares its defaults in code and merges data/settings/player-vlc over the
top. Two things matter enough to test directly:

- An absent or partial settings file must leave the command exactly as it was
  before configuration existed, so a checkout with no settings behaves as before.
- A settings file must be able to describe a *different machine*. That is the
  point of the layer: an ALSA card name or a KMS plane id differs between a Pi 4,
  a Pi 5 and a desktop, and those are values rather than branches in code.

The autouse temp_settings fixture in conftest.py already redirects SETTINGS_PATH
into a temporary directory and clears blissflixx.settings' cache between tests, so
writing settings here is isolated by construction.
"""

import json

import pytest

from blissflixx.player.vlcproc import VlcProcess
from blissflixx.settings import save


@pytest.fixture(autouse=True)
def _no_sound_cards(monkeypatch):
    """
    What these tests check is the merge of the settings file, not the machine.

    The player replaces a configured card that is absent here (the runtime
    fallback, tested in test_hardware.py). On a Pi with vc4hdmi on it, an
    arbitrary configured card would be replaced and the assertion would be
    about the Pi rather than about the settings layer. No cards means nothing
    to replace.
    """
    from blissflixx import hardware

    monkeypatch.setattr(hardware, "sound_cards", lambda *args, **kwargs: [])


FILE_OUT = "/tmp/blissflixx/bf.out"
HTTP_OUT = "http://127.0.0.1:9696/movie.mkv"


def write_settings(data):
    """Persist the player settings file the way an operator would."""
    save(VlcProcess.SETTINGS_NAME, data)


class TestSettingsLocation:
    def test_config_file_is_namespaced_under_player(self):
        assert VlcProcess.SETTINGS_NAME == "player-vlc"


class TestDefaultsWithoutSettings:
    def test_from_settings_yields_the_defaults(self):
        assert VlcProcess.from_settings().config == VlcProcess.defaults

    def test_absent_settings_file_is_not_an_error(self, settings):
        """No file at all is the common case, not a failure."""
        assert VlcProcess.from_settings().opt("binary") == VlcProcess.defaults["binary"]


class TestOverrideSemantics:
    def test_single_key_overrides(self, settings):
        write_settings({"audio_device": "hdmi:CARD=hdmi_zero,DEV=0"})
        assert (
            VlcProcess.from_settings().opt("audio_device")
            == "hdmi:CARD=hdmi_zero,DEV=0"
        )

    def test_unmentioned_keys_keep_their_defaults(self, settings):
        write_settings({"audio_device": "hdmi:CARD=hdmi_zero,DEV=0"})
        assert VlcProcess.from_settings().opt("binary") == VlcProcess.defaults["binary"]

    def test_a_full_override_need_not_repeat_the_defaults(self, settings):
        write_settings({"binary": "/opt/vlc/bin/vlc"})
        proc = VlcProcess.from_settings()
        assert proc.opt("binary") == "/opt/vlc/bin/vlc"
        assert proc.opt("extra_args") == VlcProcess.defaults["extra_args"]

    def test_empty_settings_file_is_the_same_as_absent(self, settings):
        write_settings({})
        assert VlcProcess.from_settings().config == VlcProcess.defaults

    def test_extra_args_replace_rather_than_append(self, settings):
        """
        Replacement is what makes it possible to *remove* a flag the player
        always adds. Appending would make --intf=cli impossible to drop.
        """
        write_settings({"extra_args": ["--intf=dummy"]})
        proc = VlcProcess.from_settings()
        assert proc.opt("extra_args") == ["--intf=dummy"]
        cmd = proc.build_command({"outfile": FILE_OUT})
        assert "--intf=cli" not in cmd
        assert "--intf=dummy" in cmd


class TestUnknownKeys:
    def test_unknown_key_is_ignored(self, settings):
        """
        The player must stay usable when a settings file written for a different
        version names something that no longer exists.
        """
        write_settings({"audio_device": "hdmi:CARD=hdmi_zero,DEV=0", "hwdec": "auto"})
        proc = VlcProcess.from_settings()
        assert proc.opt("audio_device") == "hdmi:CARD=hdmi_zero,DEV=0"
        assert "hwdec" not in proc.config

    def test_unknown_key_is_logged(self, settings, caplog):
        """
        Asserted through caplog, which is where cherrypy.log's output ends up.

        An earlier version of this assigned cherrypy.log directly. That replaces
        a module global for the rest of the session, so every test after it saw
        no log output at all — which is how a passing VLC reply-logging test came
        to fail depending on where in the suite it ran.
        """
        with caplog.at_level("INFO"):
            write_settings({"hwdec": "auto"})
            VlcProcess.from_settings()
        assert any("hwdec" in record.getMessage() for record in caplog.records)

    def test_typo_in_a_real_key_still_uses_the_default(self, settings):
        """A misspelt key must not silently disable the setting."""
        write_settings({"audio_devise": "hdmi:CARD=hdmi_zero,DEV=0"})
        assert (
            VlcProcess.from_settings().opt("audio_device")
            == VlcProcess.defaults["audio_device"]
        )


class TestPlatformVariants:
    """
    The reason the settings file exists: one checkout, several machines.

    These are table-driven config dicts, which is the point. Before
    configuration, expressing a second invocation meant editing a constant.
    """

    @pytest.mark.parametrize(
        "label,device",
        [
            ("pi4", "hdmi:CARD=vc4hdmi,DEV=0"),
            ("pi5", "hdmi:CARD=hdmi_zero,DEV=0"),
            ("desktop", "alsa/plughw:CARD=PCH,DEV=0"),
        ],
    )
    def test_vlc_audio_device_variants(self, settings, label, device):
        write_settings({"audio_device": device})
        cmd = VlcProcess.from_settings().build_command({"outfile": FILE_OUT})
        assert "--alsa-audio-device=" + device in cmd, label


class TestDefaults:
    def test_defaults_are_a_non_empty_dict(self):
        """A player with no defaults cannot be configured or described."""
        assert isinstance(VlcProcess.defaults, dict)
        assert VlcProcess.defaults

    def test_every_default_value_is_json_serialisable(self):
        """
        Settings are JSON, so a default that cannot round-trip through the file
        format would be a trap.
        """
        json.dumps(VlcProcess.defaults)

    def test_the_binary_default_is_set(self):
        assert VlcProcess.from_settings().opt("binary")

    def test_the_command_is_built(self):
        cmd = VlcProcess.from_settings().build_command({"outfile": HTTP_OUT})
        assert cmd


class TestConfigIsNotShared:
    def test_mutating_one_instance_does_not_affect_the_defaults(self, settings):
        proc = VlcProcess.from_settings()
        proc.config["audio_device"] = "mutated"
        assert VlcProcess.defaults["audio_device"] != "mutated"
