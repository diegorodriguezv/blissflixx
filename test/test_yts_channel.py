"""
bfch_yts_torrents

Two things matter here: a release with several qualities is played at the one
a television can use, and the row says which that is. The API is not called;
the payload is built to the shape the channel reads.
"""

import blissflixx.channels.bfch_yts_torrents as yts


def torrent(quality, size, seeds=1, url=None):
    return {
        "quality": quality,
        "type": "bluray",
        "size": "1.0 GB",
        "size_bytes": size,
        "seeds": seeds,
        "peers": seeds * 2,
        "url": url or "https://yts.example/%s" % quality,
    }


class TestQuality:
    def test_1080p_wins_over_a_smaller_720p(self):
        """
        It used to take the smallest torrent, which is 720p whenever a release
        has both -- and often the one with fewer seeds: measured on one film,
        the 720p had 2 seeds and the 1080p had 9.
        """
        chosen = yts._choose(
            [torrent("720p", 700), torrent("1080p", 1500, seeds=9)]
        )
        assert chosen["quality"] == "1080p"

    def test_720p_is_the_step_down_when_there_is_no_1080p(self):
        assert yts._choose([torrent("720p", 700)])["quality"] == "720p"

    def test_4k_is_not_preferred_even_when_it_is_the_only_one(self):
        """
        A Pi 3 cannot decode 2160p; if a release offers nothing else, playing
        the smallest is better than promising a quality the box will refuse.
        """
        chosen = yts._choose([torrent("2160p", 4000), torrent("720p", 700)])
        assert chosen["quality"] == "720p"

    def test_nothing_preferred_falls_back_to_the_smallest(self):
        chosen = yts._choose(
            [torrent("2160p", 4000), torrent("3D", 900)]
        )
        assert chosen["quality"] == "3D"


class TestTheRowSaysWhatItIs:
    def _payload(self):
        return {
            "data": {
                "movies": [
                    {
                        "title_long": "A Film (2026)",
                        "medium_cover_image": "https://img.yts.lt/a/medium-cover.jpg",
                        "rating": "7.0",
                        "imdb_code": "tt1234567",
                        "torrents": [
                            torrent("720p", 700, seeds=2),
                            torrent("1080p", 1500, seeds=9),
                        ],
                    }
                ]
            }
        }

    def test_it_asks_for_the_1080p_torrent(self):
        item = yts._extract(self._payload()).to_dict()[0]
        assert item["url"].startswith("https://yts.example/1080p")

    def test_the_subtitle_names_the_quality(self):
        item = yts._extract(self._payload()).to_dict()[0]
        assert item["subtitle"].startswith("1080p · ")
        assert "Seeds: 9" in item["subtitle"]


class TestTheQualityCeiling:
    """
    The installation's maximum quality reorders the choice; it never makes a
    film disappear. A release with only 1080p still plays on a 720p ceiling.
    """

    def _payload(self, qualities):
        return {
            "data": {
                "movies": [
                    {
                        "title_long": "A Film (2026)",
                        "medium_cover_image": "https://img.yts.lt/a/medium-cover.jpg",
                        "rating": "7.0",
                        "imdb_code": "tt1234567",
                        "torrents": [
                            torrent(q, 1500 if q == "1080p" else 700)
                            for q in qualities
                        ],
                    }
                ]
            }
        }

    def test_720_is_preferred_when_it_exists(self, settings):
        from blissflixx.settings import save

        save("system", {"max_height": 720})
        item = yts._extract(self._payload(["720p", "1080p"])).to_dict()[0]
        assert item["url"].startswith("https://yts.example/720p")
        assert item["subtitle"].startswith("720p")

    def test_a_film_only_in_1080p_still_plays(self, settings):
        from blissflixx.settings import save

        save("system", {"max_height": 720})
        item = yts._extract(self._payload(["1080p"])).to_dict()[0]
        assert item["url"].startswith("https://yts.example/1080p")

    def test_a_480_ceiling_takes_720_before_1080(self, settings):
        from blissflixx.settings import save

        save("system", {"max_height": 480})
        item = yts._extract(self._payload(["720p", "1080p"])).to_dict()[0]
        assert item["url"].startswith("https://yts.example/720p")


def movie(title, language="en", seeds=10, movie_id=None, imdb="tt1234567"):
    return {
        "id": movie_id or title,
        "title_long": title,
        "medium_cover_image": "https://img.yts.lt/assets/images/movies/x/medium-cover.jpg",
        "rating": "7.0",
        "imdb_code": imdb,
        "language": language,
        "torrents": [torrent("1080p", 1500, seeds=seeds)],
    }


class TestLanguage:
    """
    YTS has a language menu on its website but no language parameter in its
    API. The channel offers the option and filters the pages it reads.
    """

    def test_the_channel_offers_the_language_menu(self):
        schema = yts.config()["language"]
        values = [choice["value"] for choice in schema["choices"]]
        assert values[:3] == ["", "en", "foreign"]
        assert "fr" in values and "ja" in values

    def test_english_is_the_default(self):
        assert yts.config()["language"]["default"] == "en"

    def test_only_the_chosen_language_survives(self):
        payload = {
            "data": {
                "movies": [
                    movie("English", "en", seeds=30),
                    movie("French", "fr", seeds=20),
                    movie("Japanese", "ja", seeds=10),
                ]
            }
        }
        rows = yts._extract(payload, "fr").to_dict()
        assert [row["title"] for row in rows] == ["French"]

    def test_english_means_both_codes_yts_uses(self):
        """The catalogue has "en" and "eng"; its menu lists them separately."""
        payload = {
            "data": {
                "movies": [
                    movie("English", "en"),
                    movie("English too", "eng"),
                    movie("French", "fr"),
                ]
            }
        }
        english = [
            row["title"] for row in yts._extract(payload, "en").to_dict()
        ]
        foreign = [
            row["title"] for row in yts._extract(payload, "foreign").to_dict()
        ]
        assert set(english) == {"English", "English too"}
        assert foreign == ["French"]

    def test_foreign_is_everything_that_is_not_english(self):
        payload = {
            "data": {
                "movies": [
                    movie("English", "en"),
                    movie("French", "fr"),
                    movie("Japanese", "ja"),
                ]
            }
        }
        titles = [row["title"] for row in yts._extract(payload, "foreign").to_dict()]
        assert titles == ["French", "Japanese"]

    def test_a_language_feed_reads_more_than_one_page(self, monkeypatch):
        calls = []

        def fake(url, **kwargs):
            page = int(url.split("page=")[-1]) if "page=" in url else 1
            calls.append(page)
            return {
                "data": {
                    "movies": [
                        movie("English %d" % page, "en"),
                        movie("French %d" % page, "fr", movie_id="fr%d" % page),
                    ]
                }
            }

        monkeypatch.setattr(yts, "get_json", fake)
        rows = yts.feed(0, {"language": "fr"}).to_dict()
        assert len(calls) == yts._LANGUAGE_PAGES_DEFAULT
        assert [row["title"] for row in rows] == [
            "French %d" % page for page in range(1, len(calls) + 1)
        ]

    def test_without_a_language_the_feed_is_one_request(self, monkeypatch):
        calls = []

        def fake(url, **kwargs):
            calls.append(url)
            return {"data": {"movies": [movie("A", "en")]}}

        monkeypatch.setattr(yts, "get_json", fake)
        rows = yts.feed(0).to_dict()
        assert len(calls) == 1
        assert "page=" not in calls[0]
        assert [row["title"] for row in rows] == ["A"]

    def test_a_search_filters_the_same_way(self, monkeypatch):
        def fake(url, **kwargs):
            return {
                "data": {
                    "movies": [
                        movie("The Remake", "en"),
                        movie("Le Remake", "fr"),
                    ]
                }
            }

        monkeypatch.setattr(yts, "get_json", fake)
        rows = yts.search("remake", {"language": "fr"}).to_dict()
        assert [row["title"] for row in rows] == ["Le Remake"]

    def test_a_movie_repeated_on_two_pages_is_one_row(self, monkeypatch):
        def fake(url, **kwargs):
            return {"data": {"movies": [movie("Same", "fr", movie_id=7)]}}

        monkeypatch.setattr(yts, "get_json", fake)
        rows = yts.feed(0, {"language": "fr"}).to_dict()
        assert [row["title"] for row in rows] == ["Same"]

    def test_a_language_feed_is_still_one_screen_of_rows(self, monkeypatch):
        page = {"n": 0}

        def fake(url, **kwargs):
            page["n"] += 1
            return {
                "data": {
                    "movies": [
                        movie(
                            "Film %d-%d" % (page["n"], i),
                            "en",
                            seeds=i,
                            movie_id="%d-%d" % (page["n"], i),
                        )
                        for i in range(50)
                    ]
                }
            }

        monkeypatch.setattr(yts, "get_json", fake)
        rows = yts.feed(0, {"language": "en"}).to_dict()
        assert len(rows) == yts._MAX_ROWS
