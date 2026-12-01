"""
Pure parsing helpers in blissflixx.chanutils.

These are the functions that turn scraped text into the structures the rest of
BlissFlixx consumes, so they are worth pinning down: a change to a regex here
silently empties a channel's feed rather than raising.
"""

import pytest

from blissflixx.chanutils import (
    byte_size,
    convert_date,
    convert_duration,
    get_attr,
    get_text,
    get_text_content,
    movie_title_year,
    number_commas,
    release_kind,
    replace_entity,
    select_all,
    select_one,
    series_season_episode,
    title_query,
)


class TestMovieTitleYear:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("The Matrix (1999)", {"title": "The Matrix", "year": 1999}),
            ("The Matrix 1999 1080p", {"title": "The Matrix", "year": 1999}),
            (
                "Some.Movie.2019.1080p.BluRay",
                {"title": "Some Movie", "year": 2019},
            ),
            ("No Year Here", {"title": "No Year Here"}),
        ],
    )
    def test_extracts(self, raw, expected):
        assert movie_title_year(raw) == expected

    def test_title_stops_at_the_year(self):
        """
        Release-group and quality tags after the year are dropped, not kept.
        The title is used to look subtitles up, so trailing junk is removed.
        """
        assert movie_title_year("The Matrix 1999 1080p BluRay x264-GRP") == {
            "title": "The Matrix",
            "year": 1999,
        }

    def test_returns_only_title_when_no_year(self):
        result = movie_title_year("Documentary About Things")
        assert "year" not in result

    def test_dots_become_spaces(self):
        assert movie_title_year("a.b.c")["title"] == "a b c"

    @pytest.mark.parametrize(
        "raw,expected",
        [
            # How a collection folder labels the films inside it.
            ("1941 - Dumbo.avi", {"title": "Dumbo", "year": 1941}),
            ("1941 - Dumbo", {"title": "Dumbo", "year": 1941}),
            ("1941 – Dumbo.mkv", {"title": "Dumbo", "year": 1941}),
            ("(1941) Dumbo.avi", {"title": "Dumbo", "year": 1941}),
            ("1941 - Dumbo 1080p BluRay", {"title": "Dumbo", "year": 1941}),
        ],
    )
    def test_a_year_first_name_still_gives_the_film_and_its_year(self, raw, expected):
        assert movie_title_year(raw) == expected

    def test_the_container_extension_is_not_part_of_the_title(self):
        assert movie_title_year("Night.of.the.Living.Dead.mkv") == {
            "title": "Night of the Living Dead"
        }

    def test_a_title_ending_in_a_year_keeps_that_year(self):
        # Only known video extensions are stripped, or the year of a dotted
        # title would be eaten as if it were one.
        assert movie_title_year("Dr. Strangelove.1964")["year"] == 1964


class TestSeriesSeasonEpisode:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("Some Show S02E05", {"series": "Some Show", "season": 2, "episode": 5}),
            (
                "Some.Show.S10E23.1080p",
                {"series": "Some Show", "season": 10, "episode": 23},
            ),
            ("No Markers", {"series": "No Markers"}),
        ],
    )
    def test_extracts(self, raw, expected):
        assert series_season_episode(raw) == expected

    def test_series_stops_at_the_episode_marker(self):
        assert series_season_episode("Some Show S02E05 1080p x264-GRP") == {
            "series": "Some Show",
            "season": 2,
            "episode": 5,
        }

    def test_season_and_episode_are_integers(self):
        r = series_season_episode("Show S01E02")
        assert isinstance(r["season"], int)
        assert isinstance(r["episode"], int)

    def test_requires_two_digit_season_and_episode(self):
        assert "season" not in series_season_episode("Show S1E2")


class TestConvertDuration:
    @pytest.mark.parametrize(
        "iso,expected",
        [
            ("PT4M13S", "4:13"),
            ("PT1H2M3S", "1:02:03"),
            ("PT59S", "0:59"),
            ("PT5M", "5:00"),
            ("PT1H", "1:00:00"),
            ("PT1H30M", "1:30:00"),
        ],
    )
    def test_formats(self, iso, expected):
        assert convert_duration(iso) == expected

    def test_zero_padding_on_single_digits(self):
        assert convert_duration("PT1H2M3S") == "1:02:03"


class TestConvertDate:
    @pytest.mark.parametrize(
        "iso,expected",
        [
            ("2020-01-02", "2020-01-02"),
            ("2020-01-02T00:00:00", "2020-01-02"),
            ("2020-12-31T23:59:59", "2020-12-31"),
        ],
    )
    def test_iso_date_to_display(self, iso, expected):
        assert convert_date(iso) == expected

    def test_rejects_unpadded_iso(self):
        """
        datetime.fromisoformat requires zero-padded fields, so a malformed
        value raises rather than being silently mangled. Callers get the
        traceback in the API error response.
        """
        with pytest.raises(ValueError):
            convert_date("2020-1-2T00:00:00")


class TestByteSize:
    @pytest.mark.parametrize(
        "num,expected",
        [
            (0, "0.0 B"),
            (512, "512.0 B"),
            (1024, "1.0 KB"),
            (1536, "1.5 KB"),
            (1024**2, "1.0 MB"),
            (1024**3, "1.0 GB"),
        ],
    )
    def test_formats(self, num, expected):
        assert byte_size(num) == expected

    def test_negative_keeps_sign(self):
        assert byte_size(-1024).startswith("-")

    def test_custom_suffix(self):
        assert byte_size(1024, "B").endswith("B")


class TestReplaceEntity:
    def test_named_entity(self):
        assert replace_entity("a &amp; b") == "a & b"

    def test_numeric_entity(self):
        assert replace_entity("&#65;") == "A"

    def test_hex_entity(self):
        assert replace_entity("&#x41;") == "A"

    def test_leaves_plain_text_alone(self):
        assert replace_entity("plain text") == "plain text"


class TestNumberCommas:
    @pytest.mark.parametrize(
        "num,expected",
        [(0, "0"), (999, "999"), (1000, "1,000"), (1234567, "1,234,567")],
    )
    def test_formats(self, num, expected):
        assert number_commas(num) == expected

    def test_negative(self):
        assert number_commas(-1234) == "-1,234"

    def test_non_numeric_returns_zero(self):
        assert number_commas("abc") == "0"


class TestLxmlHelpers:
    """
    These take lxml elements, so a tiny hand-built tree stands in for scraped
    HTML. Verifying against a live page would make the suite depend on the
    internet and on sites that change.
    """

    def test_select_one_returns_first_match(self):
        import lxml.html

        doc = lxml.html.fromstring("<div><a>1</a><a>2</a></div>")
        el = select_one(doc, "a")
        assert el.text == "1"

    def test_select_one_returns_none_when_absent(self):
        import lxml.html

        doc = lxml.html.fromstring("<div><b>x</b></div>")
        assert select_one(doc, "a") is None

    def test_select_all_returns_list(self):
        import lxml.html

        doc = lxml.html.fromstring("<div><a>1</a><a>2</a></div>")
        assert [e.text for e in select_all(doc, "a")] == ["1", "2"]

    def test_get_attr(self):
        import lxml.html

        doc = lxml.html.fromstring('<a href="http://x">t</a>')
        assert get_attr(select_one(doc, "a"), "href") == "http://x"

    def test_get_attr_on_none_is_none(self):
        assert get_attr(None, "href") is None

    def test_get_text_strips(self):
        import lxml.html

        doc = lxml.html.fromstring("<a>  hi  </a>")
        assert get_text(select_one(doc, "a")) == "hi"

    def test_get_text_on_empty_element_is_none(self):
        import lxml.html

        doc = lxml.html.fromstring("<a></a>")
        assert get_text(select_one(doc, "a")) is None

    def test_get_text_content_includes_children(self):
        import lxml.html

        doc = lxml.html.fromstring("<div><b>bold</b> text</div>")
        assert get_text_content(select_one(doc, "div")) == "bold text"


class TestReleaseKindEpisodes:
    """Episodes a pack names by word, and season directories."""

    def test_an_episode_named_by_word(self):
        found = release_kind("The Pacific Episode 09.mp4")
        assert found == {
            "kind": "episode",
            "series": "The Pacific",
            "episode": 9,
        }

    def test_a_season_directory_sets_the_season(self):
        found = release_kind("Season 2/The Pacific Episode 09.mp4")
        assert found["series"] == "The Pacific"
        assert found["season"] == 2
        assert found["episode"] == 9

    def test_a_file_named_only_by_episode_has_no_series_to_claim(self):
        # The series is in the pack's name; a guess here would be the file
        # name itself, which the search would then use as a title.
        found = release_kind("Episode 09.mp4")
        assert found["kind"] == "episode"
        assert found["episode"] == 9
        assert "series" not in found

    def test_a_season_folder_is_read_even_when_the_file_says_nothing_else(self):
        found = release_kind("Season 2/Episode 09.mp4")
        assert found["episode"] == 9
        assert found["season"] == 2
        assert "series" not in found

    def test_a_series_folder_before_the_season_is_not_the_series(self):
        found = release_kind("The Pacific/Season 2/Episode 09.mp4")
        assert found["episode"] == 9
        assert found["season"] == 2
        assert "series" not in found

    def test_a_bare_e_marker_is_an_episode(self):
        found = release_kind("The Pacific E09 1080p")
        assert found["kind"] == "episode"
        assert found["series"] == "The Pacific"
        assert found["episode"] == 9

    def test_sxxeyy_still_works(self):
        found = release_kind("The Pacific S01E09 1080p")
        assert (found["season"], found["episode"]) == (1, 9)

    def test_a_film_is_still_a_film(self):
        found = release_kind("Spider-Man.Brand.New.Day.2026.1080p")
        assert found["kind"] == "movie"
        assert found["year"] == 2026


class TestTitleQuery:
    """The title a release name is about, for a title search."""

    def test_a_film_keeps_its_year(self):
        assert title_query(
            "Spider-Man.Brand.New.Day.2026.1080p.WEBRip.x265-NeoNoir"
        ) == {"title": "Spider-Man Brand New Day", "year": 2026}

    def test_an_episode_is_its_series(self):
        assert title_query("Some.Show.S01E02.1080p.WEB.H264-GROUP") == {
            "title": "Some Show"
        }

    def test_a_part_is_its_series(self):
        assert title_query("Scorched.Earth.Infantry.Firepower.1of3.x264.mkv") == {
            "title": "Scorched Earth Infantry Firepower"
        }

    def test_a_path_takes_the_year_from_its_folder(self):
        assert title_query(
            "The Pacific (2010) Mp4 1080p/The Pacific Episode 10.mp4"
        ) == {"title": "The Pacific", "year": 2010}

    def test_a_bare_episode_takes_its_series_from_the_pack_folder(self):
        assert title_query("The Pacific (2010) Mp4 1080p/Season 1/Episode 10.mp4") == {
            "title": "The Pacific",
            "year": 2010,
        }

    def test_a_year_that_is_the_title_is_not_repeated(self):
        assert title_query("1917") == {"title": "1917"}

    def test_a_title_beginning_with_a_year_is_not_a_year_first_name(self):
        # The year-first form needs a separator: without one this is a film
        # called "2001 A Space Odyssey", not "A Space Odyssey" from 2001.
        assert title_query("2001 A Space Odyssey") == {"title": "2001 A Space Odyssey"}

    def test_a_film_inside_a_collection_is_itself(self):
        assert title_query("Disney Collection 1937-2008/1941 - Dumbo.avi") == {
            "title": "Dumbo",
            "year": 1941,
        }
