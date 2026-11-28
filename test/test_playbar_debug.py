"""
The diagnostics the bar and its panel are built on.

Two kinds of reading, from two places that cannot answer the same way. The
source is read from the torrent process's own status lines, which are cheap and always there.
The player is asked over the lua http interface it already opens for subtitles
-- never over the cli, which is a single reply queue that stopped answering
when it was polled once a second, and which this feature must not bring back.

The stall warning is the pairing of the two clocks: the picture's position
(cannot move if the screen is frozen) and the swarm's peers (goes quiet before
the picture does, while there is still something to do about it).
"""

import os
import pathlib
import time

import pytest

import blissflixx.player.buffer as buffer
import blissflixx.player.ltproc as ltproc
import blissflixx.player.controller as player_module
import blissflixx.player.processpipe as processpipe
import blissflixx.player.vlcproc as vlcproc
import blissflixx.player.ytdlproc as ytdlproc


class _Pipe:
    """A pipeline that only says where the film is and how it is stuck."""

    def __init__(self, playback=None, stalled=0, live=False):
        self._playback = playback or {}
        self._stalled = stalled
        self._live = live
        self.procs = [self]

    def is_live(self):
        return self._live

    def playback(self):
        return self._playback

    def stalled_for(self):
        return self._stalled

    def is_started(self):
        return True

    def is_stopping(self):
        return False

    def status_msg(self):
        return "A Film"

    def waiting(self):
        return False

    def detail(self):
        return ""


def _player(pipe, paused=False):
    pl = player_module.PlaybackController()
    pl.play_pipe = pipe
    pl.play_requested_at = time.time()
    pl.paused = paused
    return pl


class TestStallWarning:
    def test_a_moving_picture_is_never_stalled(self):
        pl = _player(_Pipe(playback={"position": 10, "length": 100}))
        pl.status()
        assert "Stalled" not in pl.status()

    def test_a_frozen_picture_is_stalled_after_fifteen_seconds(self):
        pl = _player(_Pipe(playback={"position": 10, "length": 100}))
        # The position was last seen moving twenty seconds ago.
        pl._pos_last = 10
        pl._pos_changed_at = time.time() - 20
        status = pl.status()
        assert status["Stalled"] >= 15
        assert status["StallReason"] == "picture"

    def test_a_freeze_under_the_threshold_is_quiet(self):
        pl = _player(_Pipe(playback={"position": 10, "length": 100}))
        pl._pos_last = 10
        pl._pos_changed_at = time.time() - 5
        assert "Stalled" not in pl.status()

    def test_paused_is_never_stalled(self):
        """A paused film looks exactly like a frozen one, and is not."""
        pl = _player(_Pipe(playback={"position": 10, "length": 100}), paused=True)
        pl._pos_last = 10
        pl._pos_changed_at = time.time() - 60
        assert "Stalled" not in pl.status()

    def test_the_source_can_warn_before_the_picture_stops(self):
        pl = _player(_Pipe(playback={"position": 10, "length": 100}, stalled=45))
        status = pl.status()
        assert status["Stalled"] >= 30
        assert status["StallReason"] == "source"

    def test_a_quiet_source_under_the_threshold_is_quiet(self):
        pl = _player(_Pipe(playback={"position": 10, "length": 100}, stalled=12))
        assert "Stalled" not in pl.status()

    def test_a_live_stream_with_no_position_is_not_stalled(self):
        """
        A live stream answers with a position only now and then -- the rolling
        HLS window -- so the position clock reported every live channel as a
        frozen picture fifteen seconds after it started. Its clock is the input.
        """
        pl = _player(_Pipe(playback={"read_idle": 0}, live=True))
        pl._pos_last = 10
        pl._pos_changed_at = time.time() - 60
        assert "Stalled" not in pl.status()

    def test_a_live_stream_with_no_data_is_stalled(self):
        pl = _player(_Pipe(playback={"read_idle": 20}, live=True))
        status = pl.status()
        assert status["Stalled"] >= 15
        assert status["StallReason"] == "source"

    def test_a_live_stream_under_the_threshold_is_quiet(self):
        pl = _player(_Pipe(playback={"read_idle": 10}, live=True))
        assert "Stalled" not in pl.status()

    def test_a_live_stream_the_player_cannot_read_says_nothing(self):
        """No fresh snapshot is not the same as no data."""
        pl = _player(_Pipe(playback={}, live=True))
        pl._pos_changed_at = time.time() - 60
        assert "Stalled" not in pl.status()

    def test_picture_wins_over_source(self):
        pl = _player(_Pipe(playback={"position": 10, "length": 100}, stalled=45))
        pl._pos_last = 10
        pl._pos_changed_at = time.time() - 20
        assert pl.status()["StallReason"] == "picture"


class TestFailoverNote:
    def test_the_bar_is_told_which_source_is_being_tried(self):
        pl = _player(_Pipe())
        pl._failover_note = "retrying 2/4"
        assert pl.status()["Detail"] == "retrying 2/4"

    def test_the_sources_own_line_is_kept_alongside_it(self):
        pl = _player(_Pipe())
        pl.play_pipe.detail = lambda: "12% · 1.4 MB/s"
        pl._failover_note = "retrying 2/4"
        assert pl.status()["Detail"] == "retrying 2/4 · 12% · 1.4 MB/s"


class TestTheJournal:
    def test_a_frozen_stream_is_written_down_once(self, monkeypatch):
        recorded = []
        monkeypatch.setattr(
            player_module.playquality,
            "record_froze",
            lambda url: recorded.append(url),
        )
        pipe = _Pipe(playback={"read_idle": 20}, live=True)
        pipe.track = True
        pipe.sources = ["http://a"]
        pipe.source_index = 0
        pipe._media_at = time.time()
        pl = _player(pipe)
        pl.status()
        pl.status()
        assert recorded == ["http://a"]


class TestLiveReconnect:
    """A live picture frozen for twenty seconds asks the loop for another source."""

    def _live(self, read_idle, live=True, picture=True):
        pipe = _Pipe(playback={"read_idle": read_idle}, live=live)
        pipe.track = True
        pipe.sources = ["http://a", "http://b"]
        pipe.source_index = 0
        if picture:
            pipe._media_at = time.time()
        return _player(pipe)

    def _sent(self, monkeypatch, player):
        monkeypatch.setattr(player_module.playquality, "record_froze", lambda url: None)
        sent = []
        player._enqueue = lambda *items: sent.append(items)
        player.status()
        return sent

    def test_a_frozen_live_picture_asks_for_another_source(self, monkeypatch):
        player = self._live(25)
        sent = self._sent(monkeypatch, player)
        assert sent
        assert sent[0][0] == player_module.MSG_PLAYER_RECONNECT
        assert sent[0][1] == player._play_seq
        assert sent[0][2] == player._attempt_seq

    def test_it_asks_only_once_per_attempt(self, monkeypatch):
        player = self._live(25)
        sent = self._sent(monkeypatch, player)
        player.status()
        assert len(sent) == 1

    def test_nineteen_seconds_is_still_only_the_warning(self, monkeypatch):
        player = self._live(19)
        assert self._sent(monkeypatch, player) == []

    def test_a_film_does_not_restart(self, monkeypatch):
        player = self._live(25, live=False)
        assert self._sent(monkeypatch, player) == []

    def test_a_stream_without_a_picture_is_a_slow_start_not_a_freeze(self, monkeypatch):
        player = self._live(25, picture=False)
        assert self._sent(monkeypatch, player) == []


class TestThePendingPlay:
    """The bar should not go blank while the old pipe lets go of the display."""

    def test_a_clicked_play_is_shown_before_the_loop_starts_it(self):
        pl = player_module.PlaybackController()
        pl.pending = (object(), time.time() - 3, False)
        status = pl.status()
        assert status["State"] == player_module.ST_STARTING
        assert status["Title"] == "LOADING STREAM"
        assert status["Elapsed"] >= 3

    def test_it_says_when_the_play_came_from_a_playlist(self):
        pl = player_module.PlaybackController()
        pl.pending = (object(), time.time(), True)
        assert pl.status()["Playlist"] is True

    def test_an_error_is_not_hidden_by_a_pending_play(self):
        pl = player_module.PlaybackController()
        pl.pending = (object(), time.time(), False)
        pl.error = "nope"
        status = pl.status()
        assert status["Error"] is True
        assert status["State"] == player_module.ST_NOT_RUNNING

    def test_starting_the_play_clears_it_and_keeps_the_click_time(self, monkeypatch):
        pl = player_module.PlaybackController()
        pipe = _Pipe()
        pipe.start = lambda *args: None
        pl.pending = (pipe, 100.0, False)
        monkeypatch.setattr(player_module, "_start_thread", lambda *a, **k: None)
        pl._play(player_module._Play(pipe, None, None))
        assert pl.pending is None
        assert pl.play_requested_at == 100.0

    def test_queuing_a_play_announces_it_before_the_loop_runs(self, monkeypatch):
        pl = player_module.PlaybackController()
        pl.main_thread = object()
        pipe = _Pipe()
        sent = []
        monkeypatch.setattr(pl, "_enqueue", lambda *items: sent.append(items))
        pl.playPipe(pipe)
        assert pl.pending[0] is pipe
        assert sent

    def test_a_play_that_cannot_be_queued_does_not_stay_pending(self, monkeypatch):
        pl = player_module.PlaybackController()
        pl.main_thread = object()

        def full(*items):
            raise RuntimeError("full")

        monkeypatch.setattr(pl, "_enqueue", full)
        with pytest.raises(RuntimeError):
            pl.playPipe(_Pipe())
        assert pl.pending is None


class TestPlaybackFields:
    def test_position_and_length_come_from_the_player(self):
        pl = _player(_Pipe(playback={"position": 61.4, "length": 3000}))
        status = pl.status()
        assert status["Position"] == 61
        assert status["Length"] == 3000

    def test_no_position_when_the_player_will_not_say(self):
        pl = _player(_Pipe(playback={}))
        assert "Position" not in pl.status()

    def test_a_pipe_without_playback_is_not_an_error(self):
        pl = _player(_Pipe())
        assert pl.status()["State"] == player_module.ST_RUNNING


class TestVlcStatusSnapshot:
    def _proc(self, monkeypatch, payload, count):
        proc = vlcproc.VlcProcess()
        proc._http_port = 1234
        proc._http_password = "secret"

        def fake_get(name, timeout=2):
            count.append(name)
            return payload

        monkeypatch.setattr(proc, "_http_get", fake_get)
        return proc

    def test_the_snapshot_is_normalised(self, monkeypatch):
        calls = []
        payload = {
            "state": "playing",
            "time": "61",
            "length": "3000",
            "stats": {"decodedvideo": "900", "displayedpictures": "890"},
            "information": {
                "category": {
                    "Stream 0": {"Codec": "H264", "Type": "Video", "Video resolution": "1920x1080"}
                }
            },
        }
        proc = self._proc(monkeypatch, payload, calls)
        snapshot = proc.playback()
        assert snapshot["position"] == 61.0
        assert snapshot["length"] == 3000.0
        assert snapshot["stats"]["decodedvideo"] == 900.0
        assert snapshot["streams"][0]["Video resolution"] == "1920x1080"

    def test_repeated_reads_within_a_second_ask_once(self, monkeypatch):
        """
        Every open tab asks the server for the status once a second; the cache
        is what keeps that from becoming one request per tab to a player that
        is busy decoding.
        """
        calls = []
        proc = self._proc(monkeypatch, {"state": "playing", "time": "5"}, calls)
        proc.playback()
        proc.playback()
        proc.playback()
        assert len(calls) == 1

    def test_the_snapshot_expires(self, monkeypatch):
        calls = []
        proc = self._proc(monkeypatch, {"state": "playing", "time": "5"}, calls)
        proc.playback()
        proc._snapshot = (time.time() - 5, proc._snapshot[1])
        proc.playback()
        assert len(calls) == 2

    def test_an_unreachable_player_is_empty_not_fatal(self, monkeypatch):
        proc = vlcproc.VlcProcess()
        proc._http_port = None
        assert proc.playback() == {}
        assert proc._http_get("status.json") is None


class TestNormalizeStatus:
    def test_missing_information_is_survivable(self):
        snapshot = vlcproc._normalize_status({"state": "playing"})
        assert snapshot["streams"] == []
        assert snapshot["position"] is None

    def test_vlcs_own_field_names_become_the_labels_the_panel_reads(self):
        """
        The lua interface spells them "Video_resolution" and "Frame_rate"; the
        panel asks for "Video resolution" and "Frame rate". With the underscore
        passing through, the STREAMS section showed the codec and nothing else,
        on every play, which is why the panel never had a resolution to show.
        """
        payload = {
            "information": {
                "category": {
                    "Stream 0": {
                        "Type": "Video",
                        "Codec": "HEVC",
                        "Video_resolution": "1920x802",
                        "Frame_rate": "23.976216",
                    }
                }
            }
        }
        stream = vlcproc._normalize_status(payload)["streams"][0]
        assert stream["Video resolution"] == "1920x802"
        assert stream["Frame rate"] == "23.976216"

    def test_category_as_a_list(self):
        """The lua interface emits either a table or a list, depending."""
        payload = {
            "information": {
                "category": [
                    {"name": "Stream 0", "info": {"Type": "Audio", "Codec": "A52"}}
                ]
            }
        }
        snapshot = vlcproc._normalize_status(payload)
        assert snapshot["streams"] == [{"Type": "Audio", "Codec": "A52"}]


class TestTrackListing:
    def _proc(self, monkeypatch, replies):
        proc = vlcproc.VlcProcess()
        proc._http_port = 1234
        proc._http_password = "secret"

        def fake_collect(command):
            return replies.get(command, [])

        monkeypatch.setattr(proc, "_send_and_collect", fake_collect)
        return proc

    def test_the_current_track_is_marked(self, monkeypatch):
        proc = self._proc(
            monkeypatch,
            {
                "vtrack": ["+----[ Stream 0 ]", "|  1 - Video - [English] *", "+----"],
                "atrack": ["|  2 - English - [English]", "|  3 - Japanese - [Japanese] *"],
                "strack": ["|  4 - SDH - [English]", "| -1 - Disable"],
            },
        )
        tracks = proc.debug()["tracks"]
        assert [(t["kind"], t["id"], t["current"]) for t in tracks] == [
            ("video", 1, True),
            ("audio", 2, False),
            ("audio", 3, True),
            ("subtitle", 4, False),
        ]

    def test_disable_is_not_a_track(self, monkeypatch):
        proc = self._proc(monkeypatch, {"strack": ["| -1 - Disable"]})
        assert proc.debug()["tracks"] == []

    def test_the_listing_is_kept_for_half_a_minute(self, monkeypatch):
        """Three cli commands a second is exactly what this feature avoids."""
        calls = []
        proc = self._proc(monkeypatch, {"atrack": ["|  1 - A - [English]"]})
        proc._send_and_collect = lambda command: (calls.append(command), ["|  1 - A - [English]"])[1]
        proc.debug()
        proc.debug()
        proc.debug()
        assert calls.count("atrack") == 1

    def test_a_player_that_will_not_answer_is_empty(self, monkeypatch):
        proc = vlcproc.VlcProcess()
        proc._http_port = None
        assert proc.debug()["tracks"] == []


class TestPlayerDebug:
    def test_the_panel_gets_every_section(self):
        pl = _player(_Pipe(playback={"position": 10, "length": 100}))
        pl.play_pipe = _FakePipe()
        debug = pl.debug()
        assert debug["Playback"]["title"] == "A Film"
        assert debug["Source"]["name"] == "libtorrent"
        assert debug["Player"]["name"] == "vlc"
        assert [s["name"] for s in debug["Pipeline"]] == ["libtorrent", "vlc"]
        assert "cma_free_mb" in debug["Machine"]
        assert debug["Log"]["vlc"] == ["a line"]

    def test_the_source_is_whichever_engine_is_playing(self):
        """
        The panel used to take the stage *named* peerflix as the source, so a
        libtorrent play left the whole Source section empty: no swarm, no
        buffer, no space line.
        """
        pl = _player(_Pipe(playback={"position": 10, "length": 100}))
        pipe = _FakePipe()
        pipe.procs = [_Stage("libtorrent"), _Stage("vlc")]
        pl.play_pipe = pipe
        debug = pl.debug()
        assert debug["Source"]["name"] == "libtorrent"
        assert debug["Player"]["name"] == "vlc"

    def test_a_stream_play_reaches_the_source_section(self):
        """
        yt-dlp is a source without a swarm or a file inside it, and the panel
        took "no swarm" to mean "no source": a YouTube play showed no Source
        section at all.
        """
        pl = _player(_Pipe(playback={"position": 10, "length": 100}))
        pipe = _FakePipe()
        pipe.procs = [ytdlproc.YoutubeDlProcess("https://youtu.be/abc"), _Stage("vlc")]
        pl.play_pipe = pipe
        debug = pl.debug()
        assert debug["Source"]["name"] == "yt-dlp"
        assert debug["Player"]["name"] == "vlc"

    def test_a_live_stream_is_said_so(self):
        """
        The bar needs to know: a live stream has no position, only a rolling
        window, so its pill is a clock of its own rather than the player's
        number. Only a source that can know (yt-dlp) says yes.
        """
        pl = _player(_Pipe(live=True))
        assert pl.status()["Live"] is True

    def test_a_film_is_not_live(self):
        pl = _player(_Pipe())
        assert pl.status()["Live"] is False

    def test_without_a_pipe_it_still_answers(self):
        pl = player_module.PlaybackController()
        debug = pl.debug()
        assert debug["Playback"]["state"] == player_module.ST_NOT_RUNNING
        assert debug["Source"] is None


class TestSubtitleWait:
    def _proc(self, monkeypatch, replies, sleeps):
        proc = vlcproc.VlcProcess()
        proc._http_port = 1234
        proc._http_password = "secret"
        proc.proc = type("P", (), {"poll": lambda self: None})()
        calls = []

        def fake_ids(command):
            calls.append(command)
            return replies.pop(0) if replies else []

        monkeypatch.setattr(proc, "_track_ids", fake_ids)
        monkeypatch.setattr(vlcproc, "time", type("T", (), {
            "time": staticmethod(lambda: 0),
            "sleep": staticmethod(lambda seconds: sleeps.append(seconds)),
        }))
        return proc, calls

    def test_a_film_without_subtitles_asks_a_handful_of_times(self, monkeypatch):
        """
        This used to be sixty asks, one a second: sixty cli commands in the
        first minute of every YouTube video, and the cli stops answering when
        it is asked too often -- measured, "pause -> no reply".
        """
        sleeps = []
        proc, calls = self._proc(monkeypatch, [], sleeps)
        proc._wait_for_subtitles({})
        assert len(calls) == 4
        assert sleeps == [1.0, 2.0, 4.0]

    def test_the_first_listing_that_has_a_track_is_used(self, monkeypatch):
        sleeps = []
        proc, calls = self._proc(monkeypatch, [[], [], [7]], sleeps)
        sent = []
        monkeypatch.setattr(proc, "_send_command", lambda c: sent.append(c))
        proc._wait_for_subtitles({})
        assert sent == ["strack 7"]
        assert len(calls) == 3

    def test_a_user_action_ends_the_wait(self, monkeypatch):
        sleeps = []
        proc, calls = self._proc(monkeypatch, [], sleeps)
        proc._acted = True
        proc._wait_for_subtitles({})
        assert calls == []


class TestPauseTruth:
    def test_the_players_state_wins_after_the_command_settles(self):
        pl = _player(_Pipe(playback={"position": 10, "length": 100, "state": "paused"}))
        pl.paused = False
        pl._paused_at = time.time() - 5
        assert pl.status()["Paused"] is True

    def test_the_toggle_is_trusted_immediately(self):
        """The button must not flip back under the hand that pressed it."""
        pl = _player(_Pipe(playback={"position": 10, "length": 100, "state": "playing"}))
        pl.paused = True
        pl._paused_at = time.time()
        assert pl.status()["Paused"] is True

    def test_a_state_the_player_will_not_name_is_ignored(self):
        pl = _player(_Pipe(playback={"position": 10, "length": 100}))
        pl.paused = True
        pl._paused_at = time.time() - 5
        assert pl.status()["Paused"] is True


class TestNoReply:
    def test_a_command_with_no_answer_is_said_and_remembered(self, monkeypatch, capsys):
        proc = vlcproc.VlcProcess()
        monkeypatch.setattr(proc, "_send_and_collect", lambda command: None)
        assert proc._send_command("pause") is False
        assert proc.debug()["last_command"] == {"command": "pause", "replied": False}

    def test_an_answered_command_is_remembered_too(self, monkeypatch):
        proc = vlcproc.VlcProcess()
        monkeypatch.setattr(proc, "_send_and_collect", lambda command: ["ok"])
        assert proc._send_command("seek 10") is True
        assert proc.debug()["last_command"] == {"command": "seek 10", "replied": True}


class TestInputIdle:
    def _proc(self, monkeypatch, readings):
        proc = vlcproc.VlcProcess()
        proc._http_port = 1234
        proc._http_password = "secret"
        values = list(readings)

        def fake_get(name, timeout=2):
            return {"state": "playing", "time": 1, "stats": {"readbytes": values.pop(0)}}

        monkeypatch.setattr(proc, "_http_get", fake_get)
        return proc

    def test_bytes_arriving_keep_the_idle_clock_at_zero(self, monkeypatch):
        proc = self._proc(monkeypatch, [1000, 5000, 9000])
        now = [100.0]

        monkeypatch.setattr(vlcproc, "time", type("T", (), {
            "time": staticmethod(lambda: now[0]),
        }))
        first = proc.playback()          # first sample has no rate yet
        assert "read_speed" not in first
        now[0] += 1
        second = proc.playback()
        assert second["read_speed"] == 4000
        assert second["read_idle"] == 0

    def test_a_stream_with_no_bytes_from_the_start_does_not_raise(self, monkeypatch):
        """
        The first sample has no previous one, so the idle clock is only set on
        the second. If that one also carries no new bytes, the clock used to be
        read before it was ever written -- an exception inside the status the
        bar asks for once a second.
        """
        proc = self._proc(monkeypatch, [1000, 1000])
        now = [100.0]
        monkeypatch.setattr(vlcproc, "time", type("T", (), {
            "time": staticmethod(lambda: now[0]),
        }))
        proc.playback()
        now[0] += 1
        second = proc.playback()
        assert second["read_speed"] == 0
        assert second["read_idle"] == 0

    def test_a_dead_input_shows_nothing_arriving(self, monkeypatch):
        proc = self._proc(monkeypatch, [1000, 5000, 5000, 5000])
        now = [100.0]
        monkeypatch.setattr(vlcproc, "time", type("T", (), {
            "time": staticmethod(lambda: now[0]),
        }))
        proc.playback()
        now[0] += 1
        proc.playback()
        now[0] += 1
        proc._snapshot = None
        third = proc.playback()
        now[0] += 1
        proc._snapshot = None
        fourth = proc.playback()
        assert fourth["read_speed"] == 0
        assert fourth["read_idle"] >= 2


class TestDropFileCache:
    def test_one_file_is_evicted(self, tmp_path):
        path = tmp_path / "film.mkv"
        path.write_bytes(b"x" * 4096)
        assert buffer.drop_file_cache(str(path)) == 1

    def test_a_missing_file_is_not_an_error(self, tmp_path):
        assert buffer.drop_file_cache(str(tmp_path / "absent.mkv")) == 0

    def test_no_path_drops_nothing(self):
        assert buffer.drop_file_cache(None) == 0
        assert buffer.drop_file_cache("") == 0


class TestLocalFileEviction:
    def test_only_a_local_file_gets_evicted(self, tmp_path, monkeypatch):
        """
        A stream never touches this filesystem, and a torrent's buffer is the
        source stage's job. Evicting what is not being read would be a syscall
        per play for nothing.
        """
        calls = []
        monkeypatch.setattr(vlcproc, "drop_file_cache", lambda p: calls.append(p))
        monkeypatch.setattr(vlcproc, "_EVICT_EVERY", 0)

        local = tmp_path / "film.mkv"
        local.write_bytes(b"x")
        proc = vlcproc.VlcProcess()
        proc._input_url = str(local)
        proc.killing = True
        proc._evict_input()
        assert calls == []

        proc = vlcproc.VlcProcess()
        proc._input_url = "http://192.168.1.119:9696"
        proc.killing = True
        proc._evict_input()
        assert calls == []

    def test_it_drops_the_file_while_it_runs(self, tmp_path, monkeypatch):
        calls = []
        monkeypatch.setattr(vlcproc, "drop_file_cache", lambda p: calls.append(p))
        monkeypatch.setattr(vlcproc, "_EVICT_EVERY", 0)
        local = tmp_path / "film.mkv"
        local.write_bytes(b"x")

        proc = vlcproc.VlcProcess()
        proc._input_url = str(local)
        proc.killing = False

        def stop_after_one(seconds):
            # After the first eviction, the next sleep's tick stops the loop.
            if calls:
                proc.killing = True

        monkeypatch.setattr(vlcproc.time, "sleep", stop_after_one)
        proc._evict_input()
        assert calls == [str(local)]


class TestDisplayWatchdog:
    def _proc(self, monkeypatch):
        proc = vlcproc.VlcProcess()
        proc.proc = type("P", (), {"poll": lambda self: None})()
        quit_calls = []
        monkeypatch.setattr(proc, "_force_quit", lambda: quit_calls.append(1))
        monkeypatch.setattr(vlcproc.time, "sleep", lambda seconds: None)
        state = {"now": 0.0}

        def tick():
            state["now"] += 1.0
            return state["now"]

        monkeypatch.setattr(vlcproc.time, "time", tick)
        return proc, quit_calls

    def _refuse(self, proc, times):
        for _ in range(times):
            proc._observe_output("drm_vout vout display error: Atomic commit failed: No space left on device")

    def test_a_burst_that_stops_is_not_a_failure(self, monkeypatch):
        """
        Measured on rpi: eighty-four refusals over three seconds at the start
        of a film, and then the picture plays. Ending that play would be worse
        than the black screen it is trying to save.
        """
        proc, quits = self._proc(monkeypatch)
        proc._ready_seen = True
        self._refuse(proc, 84)
        assert proc._display_failures == 84
        # They arrived in a burst three seconds long, and then stopped.
        proc._display_first = 0.0
        proc._display_last = 3.0
        state = {"now": 100.0}

        def tick():
            state["now"] += 1.0
            return state["now"]

        monkeypatch.setattr(vlcproc.time, "time", tick)
        proc._watch_display()
        assert quits == []
        assert not proc.has_error()

    def test_refusals_that_keep_arriving_end_the_play(self, monkeypatch):
        proc, quits = self._proc(monkeypatch)
        proc._ready_seen = True
        calls = {"n": 0}

        def keep_refusing(seconds):
            # Every loop iteration the display refuses again.
            calls["n"] += 1
            self._refuse(proc, 1)

        monkeypatch.setattr(vlcproc.time, "sleep", keep_refusing)
        proc._watch_display()
        assert quits == [1]
        assert proc.has_error()
        assert "would not take" in proc.errors[0]

    def test_nothing_refused_is_not_a_failure(self, monkeypatch):
        proc, quits = self._proc(monkeypatch)
        proc._ready_seen = True
        proc._watch_display()
        assert quits == []
        assert not proc.has_error()

    def test_the_message_says_how_long(self, monkeypatch):
        proc, quits = self._proc(monkeypatch)
        proc._ready_seen = True
        self._refuse(proc, 6)
        proc._display_first = 0.0
        monkeypatch.setattr(vlcproc.time, "time", lambda: 60.0)
        proc._display_last = 59.0
        proc._watch_display()
        assert quits == [1]
        assert "for 60s" in proc.errors[0]


class TestSourceModeset:
    def test_the_display_follows_the_film_by_default(self):
        cmd = vlcproc.VlcProcess().build_command({"outfile": "/x"})
        assert "--drm-vout-source-modeset" in cmd

    def test_it_can_be_turned_off(self):
        cmd = vlcproc.VlcProcess({"source_modeset": "0"}).build_command({"outfile": "/x"})
        assert "--drm-vout-source-modeset" not in cmd


class _Stage:
    def __init__(self, name, **extra):
        self._name = name
        self._extra = extra

    def name(self):
        return self._name

    def debug(self):
        base = {
            "name": self._name,
            "pid": 123,
            "running": True,
            "ready_after": 1.5,
            "log": ["a line"] if self._name == "vlc" else [],
            "is_source": self._name == "libtorrent",
        }
        base.update(self._extra)
        return base


class _FakePipe(_Pipe):
    def __init__(self):
        super().__init__(playback={"position": 10, "length": 100})
        self.procs = [_Stage("libtorrent"), _Stage("vlc")]

    def debug(self):
        return {
            "title": "A Film",
            "stages": [p.debug() for p in self.procs],
        }


class TestPanelFields:
    def test_a_stream_source_says_what_it_prepared(self):
        """
        The Source section for yt-dlp:  the page asked for, how long resolving
        took, and whether the source answered with one stream or two. These are
        the things that explain a stream that will not open; a swarm of zeroes
        explains nothing.
        """
        proc = ytdlproc.YoutubeDlProcess("https://www.youtube.com/watch?v=abc")
        proc.args = {
            "outfile": "https://media.example/v",
            "slave": "https://media.example/a",
            "is_live": False,
        }
        info = proc.debug()
        assert info["is_source"] is True
        assert info["url"] == "https://www.youtube.com/watch?v=abc"
        assert info["download"] is False
        assert info["split"] is True
        assert info["live"] is False

    def test_a_source_that_downloads_does_not_claim_a_stream_shape(self):
        """
        A site yt-dlp has to download rather than resolve never answers "one
        stream or two": saying "one stream" there would be a guess.
        """
        proc = ytdlproc.YoutubeDlProcess("https://www.itv.com/watch")
        proc.args = {"outfile": processpipe.OUT_FILE, "pid": 123}
        info = proc.debug()
        assert info["download"] is True
        assert "split" not in info
        assert "live" not in info

    def test_a_source_that_has_not_answered_yet_still_answers(self):
        info = ytdlproc.YoutubeDlProcess("https://youtu.be/abc").debug()
        assert info["name"] == "yt-dlp"
        assert info["url"] == "https://youtu.be/abc"
        # "one stream" and "not live" would be guesses until it has resolved.
        assert "split" not in info
        assert "live" not in info

    def test_the_panel_shows_a_stream_source_without_torrent_lines(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        text = (root / "html" / "tags" / "playbar.html").read_text()
        assert "line('prepared in'" in text
        assert "picture and sound separately" in text
        assert "downloading to disk" in text
        assert "line('source', src.name)" in text

    def test_speed_is_read_from_the_field_the_source_sends(self):
        """
        The panel showed 0 B/s for every play because it asked the source for
        downloadSpeed, a name the source has never used; the bar reads the
        same number as speed and was right. Reported from rpitv while the bar
        said 2.3 MB/s.
        """
        html = pathlib.Path(__file__).resolve().parents[1] / "html" / "tags" / "playbar.html"
        text = html.read_text()
        assert "sw.downloadSpeed" not in text
        assert "sw.speed" in text


class TestDiagnosticDurations:
    def test_every_seconds_field_is_shown_as_h_m_s(self):
        """
        The panel is read to see how long something took or has been stuck.
        A bare "89s" has to be converted in the head; "0:01:29" does not.
        """
        root = pathlib.Path(__file__).resolve().parents[1]
        text = (root / "html" / "tags" / "playbar.html").read_text()
        assert "duration(seconds) {" in text
        # Always hours, never the m:ss short form.
        assert "return h + ':' + ('0' + m).slice(-2) + ':' + ('0' + s).slice(-2)" in text
        for field in (
            "p.elapsed",
            "p.picture_after",
            "p.stalled",
            "src.serve_after",
            "src.stalled_for",
            "src.ready_after",
            "player.picture_after",
            "pb.read_idle",
            "stage.ready_after",
        ):
            assert "self.duration(" + field + ")" in text, field
        # And none of the old bare-seconds renderings survived.
        assert "+ 's ago'" not in text
        assert "+ 's after start'" not in text
        assert "stalled + 's" not in text


class TestNavSlots:
    def test_the_pause_and_remote_slots_are_reserved_while_loading(self):
        """
        They used to be `show`n only while the film played, so the right side
        grew the instant the picture started and shoved the clock pill left.
        They are always in the row now, painted the colour of the bar so their
        width is kept and they invite no click until the picture is up.
        """
        root = pathlib.Path(__file__).resolve().parents[1]
        bar = (root / "html" / "tags" / "playbar.html").read_text()
        css = (root / "html" / "css" / "layout.css").read_text()
        assert bar.count("inactive-slot") == 2
        # Object syntax: Riot 2.0.12 mangles an empty string in a class ternary
        # (`? '' : 'inactive-slot'`) into a subtraction, so the class never
        # matches. Not State 3 alone either: a waiting picture is State 3 and
        # still loading.
        assert "'inactive-slot': status.State != 3 || starting" in bar
        assert "? '' : 'inactive-slot'" not in bar
        assert "onclick={ togglePause }" in bar
        assert ".playnav .navitems-right > li.inactive-slot" in css
        assert "pointer-events: none" in css
        assert "color: #fff" in css

    def test_the_name_spans_the_bar_and_the_controls_sit_below_it(self):
        """
        The name is the top line, across the whole bar, so a long release
        name can use the space above the controls. The controls are the right
        end of the second line; the pill and reading start it.
        """
        root = pathlib.Path(__file__).resolve().parents[1]
        bar = (root / "html" / "tags" / "playbar.html").read_text()
        css = (root / "html" / "css" / "layout.css").read_text()
        assert 'class="navibar playnav player-bar"' in bar
        assert "now-playing-title" in bar
        assert "now-playing-status" in bar
        assert "playnav-controls" in bar
        assert ".player-bar .container" in css
        assert "grid-column: 1 / -1" in css
        assert "grid-column: 2" in css
        assert "overflow-x: auto" in css

    def test_the_loading_reading_scrolls_instead_of_being_clipped(self):
        """
        The reading can be longer than the room beside the pill and before the
        controls. It scrolls sideways, like the name, rather than losing the
        end of the numbers.
        """
        root = pathlib.Path(__file__).resolve().parents[1]
        css = (root / "html" / "css" / "layout.css").read_text()
        block = css.split(".play-detail {", 1)[1].split("}", 1)[0]
        assert "overflow-x: auto" in block
        assert "overflow-y: hidden" in block
        assert "white-space: nowrap" in block

    def test_the_panel_shows_the_buffer_space_decision(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        text = (root / "html" / "tags" / "playbar.html").read_text()
        assert "line('space'" in text
        assert "buf.needed" in text
        assert "buf.free" in text

    def test_the_source_reports_the_buffer_space(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ltproc, "BUFFER_DIR", str(tmp_path))
        (tmp_path / "film.mkv").write_bytes(b"x" * 10)
        proc = ltproc.LibtorrentProcess("magnet:?xt=urn:btih:abc", None)
        proc._space_needed = 1234
        proc._space_freed = 100
        proc._space_removed = ["a", "b"]
        space = proc.debug()["buffer"]
        assert space["needed"] == 1234
        assert space["evicted"] == 100
        assert space["removed"] == 2
        assert space["free"] > 0

class TestTimeToPicture:
    def test_it_is_measured_from_the_play_request(self):
        """
        The panel's old "picture in" was VLC's own start-to-first-frame time,
        which hid the torrent and pipeline wait before it. The total is the one
        the user waited for.
        """
        pipe = _Pipe(playback={"position": 1, "length": 10})
        pipe._media_at = 112.5
        pl = _player(pipe)
        pl.play_requested_at = 100.0
        assert pl.debug()["Playback"]["picture_after"] == 12.5

    def test_it_is_unknown_until_the_first_frame(self, monkeypatch):
        pipe = _Pipe(playback={"position": 1, "length": 10})
        pl = _player(pipe)
        pl.play_requested_at = 100.0
        assert pl.debug()["Playback"]["picture_after"] is None

    def test_the_panel_shows_it_in_the_now_section(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        text = (root / "html" / "tags" / "playbar.html").read_text()
        assert "line('picture in'" in text
        assert "p.picture_after" in text
        # The player's own number stays, under a name that says what it is.
        assert "line('first frame'" in text
