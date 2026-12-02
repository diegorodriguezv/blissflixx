"""
The installation-wide maximum video quality.

A ceiling, not a filter: zero means best available, and a source that only has
a larger copy still plays. The low-memory default is for the 512 MB class of
board (Pi Zero 2 W, Orange Pi Lite); a 1 GB Pi is not caught by it.
"""

import pathlib

import pytest

from blissflixx import quality
from blissflixx.settings import load, save

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestTheSetting:
    def test_the_default_is_best_available(self, settings):
        assert quality.max_height() == 0

    def test_a_stored_value_is_read(self, settings):
        save("system", {"max_height": 720})
        assert quality.max_height() == 720

    def test_a_hand_edited_nonsense_value_is_the_default(self, settings):
        # The option is a preference; a broken file must not fail a play.
        save("system", {"max_height": "big"})
        assert quality.max_height() == 0

    def test_a_value_outside_the_interface_is_the_default(self, settings):
        save("system", {"max_height": 999})
        assert quality.max_height() == 0

    @pytest.mark.parametrize("value,expected", [(720, 720), ("480", 480), (0, 0)])
    def test_checked_accepts_the_interface_values(self, value, expected):
        assert quality.checked(value) == expected

    @pytest.mark.parametrize("value", [999, "small", None, -1])
    def test_checked_refuses_anything_else(self, value):
        with pytest.raises(ValueError):
            quality.checked(value)

    def test_the_label_says_what_it_means(self, settings):
        assert quality.label() == "Best available"
        save("system", {"max_height": 720})
        assert quality.label() == "Up to 720p"


class TestTheLowMemoryDefault:
    def _meminfo(self, tmp_path, text):
        path = tmp_path / "meminfo"
        path.write_text(text)
        return str(path)

    def test_a_512mb_board_starts_at_720(self, settings, tmp_path):
        meminfo = self._meminfo(tmp_path, "MemTotal: 485000 kB\n")
        sentence = quality.apply_low_memory_default(meminfo)
        assert "720p" in sentence
        assert "small board" in sentence
        assert load("system")["max_height"] == 720

    def test_a_1gb_board_is_left_alone(self, settings, tmp_path):
        meminfo = self._meminfo(tmp_path, "MemTotal: 926764 kB\n")
        assert quality.apply_low_memory_default(meminfo) is None
        assert "max_height" not in load("system")

    def test_a_choice_already_made_is_never_overruled(self, settings, tmp_path):
        # Zero is a choice ("best available") as much as 720 is.
        save("system", {"max_height": 0, "title": "Living room"})
        meminfo = self._meminfo(tmp_path, "MemTotal: 485000 kB\n")
        assert quality.apply_low_memory_default(meminfo) is None
        assert load("system") == {"max_height": 0, "title": "Living room"}

    def test_the_title_in_the_same_file_is_kept(self, settings, tmp_path):
        save("system", {"title": "Living room"})
        meminfo = self._meminfo(tmp_path, "MemTotal: 485000 kB\n")
        quality.apply_low_memory_default(meminfo)
        assert load("system") == {"title": "Living room", "max_height": 720}

    def test_a_missing_meminfo_is_left_alone(self, settings, tmp_path):
        assert quality.apply_low_memory_default(str(tmp_path / "absent")) is None
        assert "max_height" not in load("system")


class TestTheInstaller:
    def test_it_asks_for_the_default(self):
        source = (ROOT / "configure.sh").read_text()
        assert "blissflixx.quality default" in source

    def test_the_command_prints_only_when_it_sets_something(self, monkeypatch, capsys):
        monkeypatch.setattr(
            quality, "apply_low_memory_default", lambda: "  quality: 720p"
        )
        assert quality.main(["default"]) == 0
        assert capsys.readouterr().out == "  quality: 720p\n"

    def test_a_quiet_run_says_nothing(self, monkeypatch, capsys):
        monkeypatch.setattr(quality, "apply_low_memory_default", lambda: None)
        assert quality.main(["default"]) == 0
        assert capsys.readouterr().out == ""

    def test_a_failed_write_is_reported(self, monkeypatch, capsys):
        def broken():
            raise OSError("read-only file system")

        monkeypatch.setattr(quality, "apply_low_memory_default", broken)
        assert quality.main(["default"]) == 1
        assert "read-only file system" in capsys.readouterr().err

    def test_an_unknown_argument_is_refused(self, capsys):
        assert quality.main(["whatever"]) == 2
        assert "usage" in capsys.readouterr().err
