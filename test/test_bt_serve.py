"""
blissflixx/bt_serve.py

The HTTP and piece arithmetic that decides what a play costs. Everything that
needs libtorrent is exercised on the box; what is testable here is the part that
is easy to get wrong and expensive to get wrong in production: which bytes a
Range header asks for, which pieces a reader's position makes urgent, and which
file an out-of-range index falls back to.

The module is imported directly, which also proves it can be read without a
libtorrent install: the import of libtorrent is inside load_libtorrent().
"""

import importlib.util
import pathlib
import sys
import time
import types

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "blissflixx" / "bt_serve.py"


def load_module():
    spec = importlib.util.spec_from_file_location("bt_serve", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["bt_serve"] = module
    spec.loader.exec_module(module)
    return module


bt = load_module()

SIZE = 1000


class TestRange:
    def test_no_header_is_the_whole_file(self):
        assert bt.parse_range(None, SIZE) is None
        assert bt.parse_range("", SIZE) is None

    def test_open_ended_range_is_to_the_end(self):
        """What VLC asks for when it opens a film."""
        assert bt.parse_range("bytes=0-", SIZE) == (0, SIZE - 1)
        assert bt.parse_range("bytes=100-", SIZE) == (100, SIZE - 1)

    def test_closed_range(self):
        assert bt.parse_range("bytes=100-199", SIZE) == (100, 199)

    def test_end_past_the_file_is_clamped(self):
        assert bt.parse_range("bytes=900-99999", SIZE) == (900, SIZE - 1)

    def test_suffix_range(self):
        """The last N bytes, which is how an index at EOF can be read alone."""
        assert bt.parse_range("bytes=-500", SIZE) == (SIZE - 500, SIZE - 1)

    def test_suffix_longer_than_the_file_is_the_whole_file(self):
        assert bt.parse_range("bytes=-5000", SIZE) == (0, SIZE - 1)

    def test_a_range_starting_at_the_length_is_unsatisfiable(self):
        """
        VLC's size probe: a range that begins exactly at the length. Answering
        200 would stream the whole film to a client that wanted one number;
        416 carries the size in Content-Range, which is what the player uses.
        """
        with pytest.raises(bt.Unsatisfiable):
            bt.parse_range("bytes=1000-", SIZE)

    def test_a_range_past_the_end_is_unsatisfiable(self):
        with pytest.raises(bt.Unsatisfiable):
            bt.parse_range("bytes=1000-1010", SIZE)

    def test_a_backwards_range_is_unsatisfiable(self):
        with pytest.raises(bt.Unsatisfiable):
            bt.parse_range("bytes=200-100", SIZE)

    def test_only_the_first_of_several_ranges_is_served(self):
        """Multi-range responses need multipart bodies; no player asks for one."""
        assert bt.parse_range("bytes=0-9,20-29", SIZE) == (0, 9)

    def test_other_units_are_ignored(self):
        assert bt.parse_range("items=0-9", SIZE) is None

    def test_rubbish_is_ignored_rather_than_failing(self):
        """HTTP says an unparseable Range is ignored, not rejected."""
        assert bt.parse_range("bytes=abc", SIZE) is None
        assert bt.parse_range("bytes=", SIZE) is None


class TestWindow:
    def test_a_window_is_the_piece_and_the_seven_after_it(self):
        assert bt.window_for(10, 100) == (10, 17)

    def test_a_window_at_the_end_is_clamped(self):
        assert bt.window_for(98, 100) == (98, 100)

    def test_a_position_past_the_end_is_the_last_piece(self):
        """A reader cannot get here -- stream() clamps -- but a bad offset must
        not produce a window outside the torrent."""
        assert bt.window_for(500, 100) == (100, 100)

    def test_a_negative_position_clamps_to_the_first(self):
        assert bt.window_for(-5, 100) == (0, 7)

    def test_a_one_piece_torrent_is_one_piece(self):
        assert bt.window_for(0, 0) == (0, 0)


class FakePrefetchApp:
    """The pieces _set_prefetch reads, without a torrent or a session."""

    index = 0

    def __init__(self, percent=50):
        self.handle = FakePieceHandle()
        self.window = bt.Window(self.handle, 0, 20, 8)
        self.prefetching = False
        self.last_write_at = time.time()
        self.percent = percent

    def first_piece(self, index):
        return 0

    def last_piece_of(self, index):
        return 20

    def served_file(self):
        return {"percent": self.percent}

    _set_prefetch = bt.App._set_prefetch
    _prefetch_wanted = bt.App._prefetch_wanted


class TestServedFile:
    def test_the_played_files_share_is_measured(self):
        """The prefetch must not read ltproc's view; this stage has its own."""
        app = types.SimpleNamespace(
            index=1,
            handle=types.SimpleNamespace(file_progress=lambda: [0, 500]),
            size=lambda index: 1000,
        )
        assert bt.App.served_file(app) == {
            "length": 1000,
            "present": 500,
            "percent": 50,
        }


class TestPrefetch:
    """
    A paused play keeps fetching instead of going quiet and losing its peers.

    The reader drives the window; when it stops reading, the rest of the file
    is wanted at low priority. The window stays urgent, so a resume is served
    first and the far-ahead is switched off again.
    """

    def test_a_pause_wants_the_rest_of_the_file(self):
        app = FakePrefetchApp()
        app.window.ahead(2)  # window 2-9, low ahead 10-13
        app._set_prefetch(True)
        assert app.prefetching is True
        assert app.handle.sequential is True
        # From the piece after the window to the end of the file.
        assert all(app.handle.priorities[piece] == 1 for piece in range(10, 21))
        # The window itself is untouched.
        assert app.handle.priorities[2] == 7

    def test_reading_again_returns_to_the_window(self):
        app = FakePrefetchApp()
        app.window.ahead(2)
        app._set_prefetch(True)
        app._set_prefetch(False)
        assert app.prefetching is False
        assert app.handle.sequential is False
        # The normal four-piece look-ahead stays; the rest is released.
        assert app.handle.priorities[10] == 1
        assert app.handle.priorities[13] == 1
        assert app.handle.priorities[14] == 0
        assert app.handle.priorities[20] == 0

    def test_a_complete_file_is_not_prefetched(self):
        app = FakePrefetchApp(percent=100)
        app.window.ahead(2)
        app._set_prefetch(True)
        assert app.prefetching is False
        assert app.handle.sequential is None
        assert 14 not in app.handle.priorities

    def test_the_pause_clock_needs_a_real_gap(self):
        app = FakePrefetchApp()
        assert app._prefetch_wanted(app.last_write_at + bt.PREFETCH_AFTER - 1) is False
        assert app._prefetch_wanted(app.last_write_at + bt.PREFETCH_AFTER) is True


class TestFileChoice:
    def test_the_index_asked_for_is_played(self):
        assert bt.pick_file(3, 2) == (2, False)

    def test_a_missing_index_is_left_to_the_main_choice(self):
        """App asks pick_main() for None and -1; this helper keeps its own
        fallback for a named index that is no longer there."""
        assert bt.pick_file(3, None) == (0, False)
        assert bt.pick_file(3, -1) == (0, False)

    def test_an_index_past_the_end_falls_back_and_says_so(self):
        """
        A saved play of a pack whose file list has changed. Serving nothing is
        the old source's failure; the first file is at least a film.
        """
        assert bt.pick_file(3, 9) == (0, True)


class FakeFiles:
    """Just the three calls pick_main makes on libtorrent's file storage."""

    def __init__(self, entries):
        self.entries = entries

    def num_files(self):
        return len(self.entries)

    def file_path(self, index):
        return self.entries[index][0]

    def file_size(self, index):
        return self.entries[index][1]


class FakePieceHandle:
    """The calls Window and prime make on a torrent handle."""

    def __init__(self):
        self.priorities = {}
        self.deadlines = {}
        self.sequential = None

    def have_piece(self, piece):
        return False

    def set_sequential_download(self, value):
        self.sequential = value

    def piece_priority(self, piece, priority):
        self.priorities[piece] = priority

    def set_piece_deadline(self, piece, deadline):
        self.deadlines[piece] = deadline

    def reset_piece_deadline(self, piece):
        self.deadlines.pop(piece, None)


class FakePrimeApp:
    index = 0

    def __init__(self):
        self.handle = FakePieceHandle()
        self.window = bt.Window(self.handle, 0, 10, 8)

    def first_piece(self, index):
        return 0

    def last_piece_of(self, index):
        return 10

    prime = bt.App.prime


class TestPrime:
    def test_the_first_piece_stays_wanted(self):
        """
        Serving waits for the first piece now. Prime must not move the window
        past it: ahead(first+1) used to deprioritize first, and the player's
        first read was what put it back.
        """
        app = FakePrimeApp()
        app.prime()
        assert app.handle.priorities[0] == 7
        assert app.window.span() == [0, 7]

    def test_the_tail_is_asked_for_at_the_end_of_the_file(self):
        app = FakePrimeApp()
        app.prime()
        assert app.handle.priorities[10] == 7
        assert app.handle.deadlines[10] == 3000


class TestNoTimeouts:
    def test_metadata_waits_for_ever_by_default(self):
        """A poorly seeded torrent may take any time; the bar keeps counting."""
        assert bt.METADATA_TIMEOUT == 0

    def test_a_piece_read_has_no_timeout_by_default(self):
        """The stream waits for the piece, however long the swarm takes."""
        import inspect

        timeout = inspect.signature(bt.Alerts.read_piece).parameters["timeout"]
        assert timeout.default is None

    def test_the_alert_pump_does_not_subscribe_to_piece_progress(self):
        """
        Nothing reads piece_progress, and its volume is where the armhf build
        has crashed. read_piece and save_resume are storage alerts.
        """
        source = SCRIPT.read_text()
        assert "piece_progress_notification" not in source


class TestMainFileChoice:
    def test_the_film_beats_a_leading_advert(self):
        """
        Torrents often carry a .txt or an .nfo as index 0. Auto-play must pick
        a playable video, not the advert/readme.
        """
        files = FakeFiles(
            [
                ("Torrent Downloaded From ExtraTorrent.cc.txt", 341),
                ("The.Hunger.Games.Part.2.720p.mp4", 1077721000),
            ]
        )
        assert bt.pick_main(files) == 1

    def test_ignores_sample_and_picks_main_video(self):
        files = FakeFiles(
            [
                ("Film.sample.mkv", 20_000_000),
                ("Film.mkv", 2_000_000_000),
                ("Film.eng.srt", 84_000),
            ]
        )
        assert bt.pick_main(files) == 1

    def test_season_pack_picks_first_episode_not_largest(self):
        files = FakeFiles(
            [
                ("Show.S01E03.1080p.mkv", 1_200_000_000),
                ("Show.S01E01.1080p.mkv", 1_100_000_000),
                ("Show.S01E02.1080p.mkv", 1_150_000_000),
            ]
        )
        assert bt.pick_main(files) == 1

    def test_multi_season_pack_picks_earliest_episode(self):
        files = FakeFiles(
            [
                ("Show.S03E01.mkv", 1_000_000_000),
                ("Show.S01E02.mkv", 900_000_000),
                ("Show.S01E01.mkv", 800_000_000),
                ("Show.S02E01.mkv", 1_200_000_000),
            ]
        )
        assert bt.pick_main(files) == 2

    def test_movie_pack_picks_first_by_natural_name_order(self):
        files = FakeFiles(
            [
                ("Home Alone 3 (1997).mkv", 2_000_000_000),
                ("Home Alone 1 (1990).mkv", 1_500_000_000),
                ("Home Alone 2 (1992).mkv", 1_800_000_000),
            ]
        )
        assert bt.pick_main(files) == 1

    def test_deprioritizes_extras_in_favor_of_episodes(self):
        files = FakeFiles(
            [
                ("Show/Extras/Season 1 Extra 1 - Intro.mkv", 100_000_000),
                ("Show/Season 1/Show.S01E02.mkv", 900_000_000),
                ("Show/Season 1/Show.S01E01.mkv", 800_000_000),
            ]
        )
        assert bt.pick_main(files) == 2

    def test_deprioritizes_extras_when_no_episode_markers(self):
        files = FakeFiles(
            [
                ("Collection/Extras/Making Of.mkv", 500_000_000),
                ("Collection/Part 1.mkv", 700_000_000),
                ("Collection/Part 2.mkv", 900_000_000),
            ]
        )
        assert bt.pick_main(files) == 1

    def test_without_a_video_the_largest_file_is_used(self):
        files = FakeFiles([("readme.txt", 100), ("cover.jpg", 900)])
        assert bt.pick_main(files) == 1

    def test_an_empty_or_zero_length_list_is_index_zero(self):
        assert bt.pick_main(FakeFiles([])) == 0
        assert bt.pick_main(FakeFiles([("a.bin", 0), ("b.bin", 0)])) == 0


class TestResumeNames:
    def test_metadata_and_resume_live_together_under_the_buffer(self):
        torrent, resume = bt.resume_names("/data/downloads", "abc123")
        assert torrent == "/data/downloads/.bf-torrent/abc123.torrent"
        assert resume == "/data/downloads/.bf-torrent/abc123.fastresume"

    def test_the_directory_is_hidden_so_the_buffer_reads_as_downloads(self):
        torrent, _resume = bt.resume_names("/data/downloads", "abc123")
        assert pathlib.Path(torrent).parent.name.startswith(".")


class FakeHashes:
    def __init__(self, v1=None, v2=None):
        self.v1, self.v2 = v1, v2

    def has_v1(self):
        return self.v1 is not None


class TestInfoHash:
    def test_v1_is_preferred(self):
        assert bt.hash_text(FakeHashes("aa", "bb")) == "aa"

    def test_a_v2_only_torrent_uses_its_v2_hash(self):
        assert bt.hash_text(FakeHashes(None, "bb")) == "bb"


class FakeError:
    def __init__(self, value, message=""):
        self._value = value
        self._message = message

    def value(self):
        return self._value

    def message(self):
        return self._message


class TestErrorText:
    def test_success_is_silence(self):
        """An error_code with value 0 is truthy in this binding, so it must be
        read by value or every successful read_piece would look like a failure."""
        assert bt.error_text(FakeError(0)) == ""

    def test_a_failure_says_what_happened(self):
        assert bt.error_text(FakeError(2, "no such file")) == "no such file"

    def test_a_failure_without_a_message_still_names_its_code(self):
        assert bt.error_text(FakeError(7)) == "error 7"

    def test_nothing_at_all_is_silence(self):
        assert bt.error_text(None) == ""


class TestAtomicWrite:
    def test_creates_the_directory_it_holds(self, tmp_path):
        """
        The resume directory lives under the buffer and does not exist on a
        first play. Failing here lost the .torrent and then, on the periodic
        save, killed the process and the stream with it.
        """
        target = tmp_path / "downloads" / ".bf-torrent" / "abc.torrent"
        bt.atomic_write(str(target), b"metadata")
        assert target.read_bytes() == b"metadata"

    def test_an_old_file_is_replaced_whole(self, tmp_path):
        target = tmp_path / "abc.fastresume"
        bt.atomic_write(str(target), b"one")
        bt.atomic_write(str(target), b"two")
        assert target.read_bytes() == b"two"
        assert not (tmp_path / "abc.fastresume.part").exists()


class TestStorageErrorIsNotFatal:
    def test_a_storage_error_is_a_warning_not_a_fatal_line(self, capsys):
        """
        The application treats "bf-bt: error " as the play failing. A storage
        error is recoverable -- the opening piece is rechecked and re-fetched
        -- so it must not wear that prefix, or the recovery is killed before it
        can run.
        """

        # The handler dispatches on the alert's type name, so the class has to
        # be named the way libtorrent names the alert.
        Alert = type(
            "file_error_alert",
            (),
            {
                "error": None,
                "message": lambda self: "No such file or directory",
            },
        )

        alerts = bt.Alerts(session=None, lt=None)
        alerts.handle(Alert())
        out = capsys.readouterr().out
        assert "bf-bt: warning No such file or directory" in out
        assert "bf-bt: error" not in out


class TestPriorities:
    def test_only_the_played_file_is_wanted(self):
        assert bt.file_priorities(3, 1, []) == [0, bt.WANTED, 0]

    def test_the_subtitles_are_wanted_too(self):
        assert bt.file_priorities(4, 2, [3]) == [0, 0, bt.WANTED, bt.WANTED]

    def test_a_file_named_out_of_range_is_ignored(self):
        assert bt.file_priorities(2, 9, [7]) == [0, 0]

    def test_the_played_file_stays_wanted_though_its_pieces_do_not(self):
        """
        The file priority is what makes libtorrent write the film into its own
        file instead of a hidden part file. Switching it off to control pieces
        one by one left a play that worked and no film on the card.
        """
        assert bt.file_priorities(2, 0, [])[0] == bt.WANTED

    def test_no_pieces_are_wanted_without_subtitles(self):
        assert bt.subtitle_pieces(4, []) == [0, 0, 0, 0]

    def test_only_the_subtitle_ranges_are_wanted(self):
        w = bt.WANTED
        assert bt.subtitle_pieces(10, [(6, 7)]) == [0, 0, 0, 0, 0, 0, w, w, 0, 0]

    def test_ranges_are_clamped_to_the_torrent(self):
        assert bt.subtitle_pieces(3, [(2, 9)]) == [0, 0, bt.WANTED]
        assert bt.subtitle_pieces(3, [(-2, 0)]) == [bt.WANTED, 0, 0]


class TestTopEntry:
    def test_a_single_file_is_its_own_entry(self):
        assert bt.top_entry("Film.mkv") == "Film.mkv"

    def test_a_pack_yields_the_folder(self):
        """Deleting the episode's name would miss the pack and delete nothing;
        deleting the folder is right only for entries that are not playing."""
        assert bt.top_entry("Pack/Episode1.mkv") == "Pack"

    def test_windows_separators_are_understood(self):
        assert bt.top_entry("Pack\\Episode1.mkv") == "Pack"

    def test_an_empty_path_names_nothing(self):
        assert bt.top_entry("") == ""


class TestSourceUrl:
    def test_the_apps_marker_is_removed(self):
        """
        The play URL carries which file to play; a .torrent fetched with it is a
        404 from any plain file server.
        """
        assert (
            bt.source_url("http://host/film.torrent?bf_torr_idx=2")
            == "http://host/film.torrent"
        )

    def test_other_query_parameters_are_kept(self):
        assert (
            bt.source_url("http://host/film.torrent?token=abc&bf_torr_idx=1")
            == "http://host/film.torrent?token=abc"
        )

    def test_a_url_without_a_query_is_untouched(self):
        url = "http://host/film.torrent"
        assert bt.source_url(url) == url

    def test_the_fetch_looks_like_a_browser(self):
        """
        Some hosts answer 403 to Python-urllib and 200 to a browser UA for the
        same file. EliteTorrent does; the fetch must not wear the library's
        default name.
        """
        req = bt.torrent_request("http://host/film.torrent?bf_torr_idx=2")

        assert req.full_url == "http://host/film.torrent"
        assert "Mozilla" in req.headers["User-agent"]
        assert "bittorrent" in req.headers["Accept"]

    def test_a_non_ascii_filename_is_percent_encoded(self):
        # DivxTotal names some episodes with a multiplication sign. http.client
        # encodes the request line as ASCII, so this has to be a valid URI
        # before it is sent.
        req = bt.torrent_request(
            "https://divxtotal.foo/Ted-Lasso-4×03.mp4.torrent?bf_torr_idx=-1"
        )

        assert req.full_url == "https://divxtotal.foo/Ted-Lasso-4%C3%9703.mp4.torrent"


class TestReadSpans:
    """
    Which pieces a read touches. In a pack the file's offset and the torrent's
    are different things, and mixing them up served one episode out of
    another's pieces.
    """

    def spans(self, *args):
        return list(bt.read_spans(*args))

    def test_a_file_at_the_start_is_read_in_order(self):
        assert self.spans(0, 1000, 256, 0, 999) == [
            (0, 0, 256),
            (1, 0, 256),
            (2, 0, 256),
            (3, 0, 232),
        ]

    def test_the_middle_of_a_read_is_clamped_to_the_range(self):
        assert self.spans(0, 1000, 256, 100, 300) == [(0, 100, 156), (1, 0, 45)]

    def test_a_file_starting_mid_piece_reads_from_its_own_offset(self):
        """The second episode of a pack begins part way into a piece."""
        spans = self.spans(151, 600, 256, 0, 599)
        assert spans[0] == (0, 151, 105)
        assert spans == [(0, 151, 105), (1, 0, 256), (2, 0, 239)]

    def test_a_read_never_spills_into_the_next_file(self):
        """
        A file that ends inside a piece shares that piece with the next file;
        the last chunk must stop at the file's last byte.
        """
        spans = self.spans(0, 100, 256, 0, 99)
        assert spans == [(0, 0, 100)]

    def test_a_range_past_the_end_is_clamped(self):
        assert self.spans(0, 100, 256, 90, 99999) == [(0, 90, 10)]


class TestWindowWithinFile:
    """
    The window must not cross into the next episode of a pack. Measured on a
    real 10-episode pack, it fetched 36MB of episode three while episode two
    played.
    """

    def test_a_window_stops_at_the_files_last_piece(self):
        """There is nothing after the file's last piece to prefetch, and the
        pieces after it belong to the next episode."""
        first, last = 98, 177
        lo, hi = bt.window_within(177, first, last)
        assert (lo, hi) == (177, 177)

    def test_a_window_starts_at_the_files_first_piece(self):
        lo, hi = bt.window_within(98, 98, 177)
        assert (lo, hi) == (98, 105)

    def test_a_read_reported_outside_the_file_is_clamped_into_it(self):
        assert bt.window_within(10, 98, 177) == (98, 105)
        assert bt.window_within(900, 98, 177) == (177, 177)

    def test_a_single_piece_file_is_one_piece(self):
        assert bt.window_within(5, 5, 5) == (5, 5)


class TestCheckingPercent:
    def test_a_check_reports_how_far_it_has_got(self):
        assert bt.checking_percent("checking_files", 50, 200) == 25

    def test_anything_else_is_not_a_check(self):
        assert bt.checking_percent("downloading", 50, 200) is None
        assert bt.checking_percent("finished", 200, 200) is None

    def test_reading_resume_data_is_instant_and_not_reported(self):
        assert bt.checking_percent("checking_resume_data", 0, 200) is None

    def test_a_torrent_with_no_pieces_is_not_a_percentage(self):
        assert bt.checking_percent("checking_files", 0, 0) is None


class StorageErrorText:
    def value(self):
        return 2

    def message(self):
        return "No such file or directory"


def file_error(path):
    class file_error_alert:
        def __init__(self):
            self.error = StorageErrorText()
            self.file = path

        def message(self):
            return "No such file or directory"

    return file_error_alert()


def torrent_error():
    class torrent_error_alert:
        def __init__(self):
            self.error = StorageErrorText()

        def message(self):
            return "No such file or directory"

    return torrent_error_alert()


class TestStorageErrors:
    """
    The Odyssey failure: libtorrent reported the in-torrent subtitles present,
    their `Subs/` directory was gone, and reading one raised file_error_alert.
    That killed the whole stage, and with it the film. A subtitle is not the
    film; only the film's own storage error is fatal.
    """

    FILM = "/save/The Film.mp4"

    def _alerts(self):
        return bt.Alerts(None, None, self.FILM)

    def test_a_subtitle_error_is_a_warning_not_a_failure(self, capsys):
        alerts = self._alerts()
        alerts.handle(file_error("/save/Subs/English.srt"))
        assert alerts.fatal is None
        assert alerts.fatal_file is None
        assert "Subs/English.srt" in capsys.readouterr().out

    def test_the_films_own_error_is_fatal(self, capsys):
        alerts = self._alerts()
        alerts.handle(file_error(self.FILM))
        assert alerts.fatal == "No such file or directory"
        assert alerts.fatal_file == self.FILM

    def test_a_normalised_film_path_is_still_the_film(self):
        alerts = self._alerts()
        alerts.handle(file_error("/save/./The Film.mp4"))
        assert alerts.fatal == "No such file or directory"

    def test_a_generic_error_waits_for_the_file_error_that_names_it(self):
        alerts = self._alerts()
        alerts.handle(torrent_error())
        assert alerts.fatal is None
        assert alerts.pending is not None
        alerts.handle(file_error("/save/Subs/English.srt"))
        assert alerts.fatal is None
        assert alerts.pending is None

    def test_a_generic_error_with_no_file_error_eventually_fails(self):
        alerts = self._alerts()
        alerts.handle(torrent_error())
        assert not alerts.pending_expired()
        # The library emitted no file error: the grace passes.
        alerts.pending = (alerts.pending[0], alerts.pending[1] - bt.PENDING_GRACE - 1)
        assert alerts.pending_expired()
        alerts.promote_pending()
        assert alerts.fatal == "No such file or directory"

    def test_a_broken_subtitle_is_reported_once(self, capsys):
        alerts = self._alerts()
        for _ in range(4):
            alerts.handle(file_error("/save/Subs/English.srt"))
        assert capsys.readouterr().out.count("Subs/English.srt") == 1

    def test_clearing_forgets_everything_about_the_error(self):
        alerts = self._alerts()
        alerts.handle(torrent_error())
        alerts.handle(file_error(self.FILM))
        alerts.clear_fatal()
        assert alerts.fatal is None
        assert alerts.fatal_file is None
        assert alerts.pending is None


class FakeHandle:
    def __init__(self):
        self.rechecked = 0
        self.states = iter(["downloading", "checking_files", "downloading"])

    def force_recheck(self):
        self.rechecked += 1

    def status(self):
        import types

        return types.SimpleNamespace(state=next(self.states, "downloading"))


class FakeApp:
    def __init__(self):
        self.handle = FakeHandle()
        self.alerts = bt.Alerts(None, None, "/save/The Film.mp4")
        self.cropped = 0
        self.primed = 0

    def crop(self):
        self.cropped += 1

    def prime(self):
        self.primed += 1

    def status(self):
        return {"state": "checking_files"}


class TestRecheck:
    def test_it_rechecks_then_rearms_the_pieces(self, monkeypatch):
        # The waits are about wall time; the mechanics are what is tested.
        monkeypatch.setattr(bt.time, "sleep", lambda seconds: None)
        app = FakeApp()
        assert bt.recheck(app, {"now": False}) is True
        assert app.handle.rechecked == 1
        assert app.cropped == 1
        assert app.primed == 1

    def test_stopping_ends_the_recheck(self, monkeypatch):
        monkeypatch.setattr(bt.time, "sleep", lambda seconds: None)
        app = FakeApp()
        app.handle.states = iter(["downloading"] * 50)
        assert bt.recheck(app, {"now": True}) is False
