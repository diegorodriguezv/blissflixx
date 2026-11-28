"""
The player readiness check (`blissflixx-doctor`).

Installing a player is not the same as being able to run it: the KMS and ALSA
device names in the defaults are specific to one model. This checks what is
actually present and says what to do about what is missing.

The checks are derived from VLC's defaults rather than hardcoded, so a new
required option is covered without editing the script. That is what most of
these tests protect.

Everything that shells out is stubbed; nothing here runs a player.
"""

import pytest

from blissflixx import doctor as check_players


class TestPlanningIsDerivedFromDefaults:
    """
    The important property: the checks come from the player's own defaults, so
    they cannot fall behind the code.
    """

    def test_the_binary_is_always_checked_first(self):
        first = check_players.plan_checks()[0]
        assert first.kind == "executable"
        assert first.label == "binary"

    def test_flags_are_recorded_for_context(self):
        """
        Informational, not verified, but they make a failure report say what the
        player was actually asked to do.
        """
        labels = [c.label for c in check_players.plan_checks()]
        assert "flags" in labels

    def test_plan_reflects_overridden_config(self, settings):
        """
        The plan follows the settings, not just the defaults: a user who moved
        the binary should be checked for that instead.
        """
        from blissflixx.settings import save

        save("player-vlc", {"binary": "/opt/vlc/bin/vlc"})
        checks = check_players.plan_checks()
        assert checks[0].value == "/opt/vlc/bin/vlc"

    def test_unknown_config_key_does_not_break_planning(self, settings):
        """
        A settings file written for a newer version names things this does not
        check; planning must not fall over on them.
        """
        from blissflixx.settings import save

        save("player-vlc", {"something_new": 1, "another": ["x"]})
        assert check_players.plan_checks()


class TestExecutingChecks:
    def test_executable_found_on_path(self):
        check = check_players.Check("binary", "executable", "python3")
        result = check_players.run_check(check)
        assert result.ok is True
        assert "python3" in result.detail

    def test_executable_missing(self):
        check = check_players.Check("binary", "executable", "definitely_not_here")
        result = check_players.run_check(check)
        assert result.ok is False
        assert "not on PATH" in result.detail

    def test_absolute_path_is_checked_directly(self):
        import pathlib

        root = pathlib.Path(check_players.__file__).resolve().parents[1]
        check = check_players.Check("binary", "executable", str(root / "configure.sh"))
        assert check_players.run_check(check).ok is True

    def test_informational_always_passes(self):
        check = check_players.Check("flags", "informational", "--foo --bar")
        result = check_players.run_check(check)
        assert result.ok is True
        assert result.detail == "--foo --bar"

    def test_unknown_kind_fails_loudly(self):
        check = check_players.Check("x", "nonsense", "y")
        result = check_players.run_check(check)
        assert result.ok is False
        assert "unknown check kind" in result.detail


class TestReadinessAggregation:
    def _results(self, oks):
        return [
            check_players.Result(check_players.Check("l", "executable", "v%d" % i), ok)
            for i, ok in enumerate(oks)
        ]

    def test_all_ok_is_ready(self):
        assert check_players.is_ready(self._results([True, True]))

    def test_any_failure_is_not_ready(self):
        assert not check_players.is_ready(self._results([True, False]))

    def test_informational_checks_do_not_affect_readiness(self):
        """Otherwise the player would be reported broken just for having flags."""
        results = self._results([True])
        results.append(
            check_players.Result(
                check_players.Check("flags", "informational", "--x"), True
            )
        )
        assert check_players.is_ready(results)

    def test_no_checks_is_not_ready(self):
        """Better to report nothing known as not-ready than to claim a pass."""
        assert not check_players.is_ready([])

    def test_missing_lists_the_values(self):
        assert check_players.missing(self._results([False, True, False])) == [
            "v0",
            "v2",
        ]

    def test_missing_ignores_informational(self):
        results = self._results([False])
        results.append(
            check_players.Result(
                check_players.Check("flags", "informational", "--x"), False
            )
        )
        assert check_players.missing(results) == ["v0"]


class TestReportRendering:
    def test_missing_is_labelled(self):
        results = [
            check_players.Result(
                check_players.Check("binary", "executable", "cvlc"), False
            )
        ]
        out = check_players.render(results)
        assert "MISSING" in out
        assert "VLC" in out

    def test_ok_is_labelled(self):
        results = [
            check_players.Result(
                check_players.Check("binary", "executable", "cvlc"), True
            )
        ]
        assert "[ok]" in check_players.render(results)

    def test_flags_shown_without_a_verdict(self):
        """
        Built through run_check, which is how a real result is produced: the
        flag text lives in detail, not in the check's value.
        """
        results = [
            check_players.run_check(
                check_players.Check("flags", "informational", "--intf=dummy")
            )
        ]
        out = check_players.render(results)
        assert "--intf=dummy" in out
        assert "[ok]" not in out

    def test_the_player_is_named_once(self):
        results = [
            check_players.Result(
                check_players.Check("binary", "executable", "cvlc"), True
            )
        ] * 2
        assert check_players.render(results).count("VLC\n") == 1


class TestMainExitCode:
    def test_zero_when_ready(self, capsys, monkeypatch):
        results = [
            check_players.Result(check_players.Check("binary", "executable", "x"), True)
        ]
        monkeypatch.setattr(check_players, "run_all", lambda: results)
        assert check_players.main([]) == 0
        assert "VLC is ready" in capsys.readouterr().out

    def test_one_when_missing(self, capsys, monkeypatch):
        results = [
            check_players.Result(
                check_players.Check("binary", "executable", "x"), False
            )
        ]
        monkeypatch.setattr(check_players, "run_all", lambda: results)
        assert check_players.main([]) == 1
        out = capsys.readouterr().out
        assert "VLC is NOT ready" in out
        assert "apt install vlc" in out
