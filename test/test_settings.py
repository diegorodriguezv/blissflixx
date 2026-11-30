"""
Settings persistence.

blissflixx.settings caches loaded values in a module-level dict and reads/writes
JSON files under data/settings. The file is the truth: the cache is checked
against the file before it is used, load returns a copy, and saves are atomic.
The conftest fixture redirects the directory to a temporary one, so these tests
never touch a real install.
"""

import json
import stat

import pytest

from blissflixx import settings as settings_module


class TestLoad:
    def test_missing_file_returns_empty_dict(self, settings):
        assert settings.load("nothing-here") == {}

    def test_missing_file_is_not_cached(self, settings):
        settings.load("nothing-here")
        assert "nothing-here" not in settings._cache

    def test_load_after_save(self, settings):
        settings.save("channels", {"bfch_x": {"disabled": True}})
        settings._cache.clear()
        assert settings.load("channels") == {"bfch_x": {"disabled": True}}

    def test_save_writes_json_to_disk(self, settings, tmp_path):
        settings.save("subtitles", {"lang": "fra"})
        path = tmp_path / "settings" / "subtitles"
        assert json.loads(path.read_text()) == {"lang": "fra"}

    def test_load_reads_hand_edited_file(self, settings, tmp_path):
        path = tmp_path / "settings" / "channels"
        path.write_text(json.dumps({"a": {"disabled": False}}))
        assert settings.load("channels") == {"a": {"disabled": False}}

    def test_a_corrupt_file_reads_as_empty(self, settings, tmp_path):
        path = tmp_path / "settings" / "channels"
        path.write_text("{not json")
        assert settings.load("channels") == {}
        # A file fixed in place is read on the next load, not remembered as bad.
        path.write_text('{"a": 1}')
        assert settings.load("channels") == {"a": 1}


class TestTheFileIsTheTruth:
    """
    An edit made outside this process -- configure.sh, or by hand -- is seen
    without restarting the server. The cache is an optimisation, not the state.
    """

    def test_an_external_edit_is_seen(self, settings, tmp_path):
        settings.save("k", {"v": 1})
        (tmp_path / "settings" / "k").write_text('{"v": 222}')
        assert settings.load("k") == {"v": 222}

    def test_an_external_deletion_is_seen(self, settings, tmp_path):
        settings.save("k", {"v": 1})
        (tmp_path / "settings" / "k").unlink()
        assert settings.load("k") == {}

    def test_a_save_updates_what_load_returns(self, settings):
        settings.save("k", {"v": 1})
        assert settings.load("k") == {"v": 1}
        settings.save("k", {"v": 2})
        assert settings.load("k") == {"v": 2}


class TestCopies:
    """
    A caller that mutates what it loaded is working on its own document. The
    channel settings were the reason this matters: they are edited in place and
    saved, and that must not edit what every other reader sees.
    """

    def test_load_returns_a_copy(self, settings):
        settings.save("k", {"a": 1, "nested": {"b": 2}})
        first = settings.load("k")
        first["a"] = 9
        first["nested"]["b"] = 9
        assert settings.load("k") == {"a": 1, "nested": {"b": 2}}

    def test_save_copies_what_it_is_given(self, settings):
        data = {"a": 1}
        settings.save("k", data)
        data["a"] = 9
        assert settings.load("k") == {"a": 1}


class TestAtomicWrites:
    def test_no_temporary_file_is_left_behind(self, settings, tmp_path):
        settings.save("k", {"v": 1})
        leftovers = [
            p for p in (tmp_path / "settings").iterdir() if p.name.startswith(".")
        ]
        assert leftovers == []

    def test_a_value_that_cannot_be_encoded_keeps_the_previous_file(
        self, settings, tmp_path
    ):
        settings.save("k", {"v": 1})
        with pytest.raises(TypeError):
            settings.save("k", {"v": object()})
        assert settings.load("k") == {"v": 1}
        leftovers = [
            p for p in (tmp_path / "settings").iterdir() if p.name.startswith(".")
        ]
        assert leftovers == []

    def test_save_creates_the_directory(self, settings, tmp_path, monkeypatch):
        target = tmp_path / "deep" / "dir"
        monkeypatch.setattr(settings_module, "SETTINGS_PATH", str(target))
        settings.save("k", {"v": 1})
        assert (target / "k").exists()

    def test_the_file_is_readable(self, settings, tmp_path):
        settings.save("k", {"v": 1})
        mode = stat.S_IMODE((tmp_path / "settings" / "k").stat().st_mode)
        assert mode == 0o644


class TestChannelSettingsUsage:
    """
    The settings module is consumed through blissflixx/api/channels rather than
    directly, so check the shape it relies on.
    """

    def test_disabled_flag_round_trip(self, settings):
        from blissflixx.api.channels import InstalledChannels

        inst = InstalledChannels.__new__(InstalledChannels)
        inst.settings = settings.load("channels")
        inst.disableChannel("bfch_test")
        assert inst.isEnabled("bfch_test") is False
        settings._cache.clear()
        assert settings.load("channels")["bfch_test"]["disabled"] is True

    def test_unknown_channel_is_enabled_by_default(self, settings):
        from blissflixx.api.channels import InstalledChannels

        inst = InstalledChannels.__new__(InstalledChannels)
        inst.settings = {}
        assert inst.isEnabled("bfch_never_seen") is True


class TestSettingsModuleSurface:
    def test_exposes_load_and_save(self):
        assert callable(settings_module.load)
        assert callable(settings_module.save)

    def test_path_uses_redirected_settings_dir(self, settings, tmp_path):
        settings.save("probe", {"x": 1})
        assert (tmp_path / "settings" / "probe").exists()
