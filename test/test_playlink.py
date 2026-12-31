import pytest
import requests

from blissflixx.api import playlink
from blissflixx.api.common import ApiError
from blissflixx.chanutils import UrlInfo

PLAYLIST = "https://2gblive.akamaized.net/hls/live/2033805/2GB/index.m3u8"


class _Reply:
    """The parts of a requests response UrlInfo reads."""

    def __init__(self, body):
        self.body = body.encode("utf-8") if isinstance(body, str) else body
        self.pos = 0
        self.raw = self

    def read(self, size, decode_content=False):
        chunk = self.body[self.pos : self.pos + size]
        self.pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestReadingAPage:
    @pytest.fixture
    def reply(self, monkeypatch):
        def _reply(body, url="http://example.com/"):
            monkeypatch.setattr(requests, "get", lambda _url, **kw: _Reply(body))
            return UrlInfo(url)

        return _reply

    def test_a_page_gives_up_its_title(self, reply):
        info = reply("<html><head><title>A Page</title></head></html>")
        assert info.get_html_title() == "A Page"

    def test_a_stream_has_no_title_to_give(self, reply):
        """
        Pasting an .m3u8 into Play URL used to index straight through the
        missing <title> and come back as a 500 with a traceback.
        """
        info = reply("#EXTM3U\n#EXT-X-VERSION:3\n")
        assert info.get_html_title() is None

    def test_neither_does_an_empty_reply(self, reply):
        assert reply("").get_html_title() is None

    def test_youtube_metadata_past_the_ordinary_cap_is_read(self, reply):
        """
        YouTube's head grew: the meta tags sit around 840KB into the page,
        behind a large block of initial data. A 512KB read saw none of them,
        and the Play URL box failed on the missing duration.
        """
        filler = "<!-- " + ("x" * 600000) + " -->"
        body = (
            "<html><head>"
            + filler
            + "<title>A Video</title>"
            + '<meta property="og:description" content="The description">'
            + '<meta property="og:image" content="https://img/x.jpg">'
            + '<meta itemprop="duration" content="PT4M13S">'
            + '<meta itemprop="datePublished" content="2020-01-02T00:00:00">'
            + '<span itemprop="author"><link itemprop="name" content="A Channel"></span>'
            + "</head><body>"
            + ("y" * 2000000)
            + "</body></html>"
        )
        info = reply(body, "https://www.youtube.com/watch?v=x")
        assert info.get_html_title() == "A Video"
        assert info.get_youtube_video_length() == "4:13"
        assert info.get_youtube_video_channel() == "A Channel"
        assert info.get_youtube_video_publish_date() == "2020-01-02"
        assert info.get_youtube_video_thumbnail() == "https://img/x.jpg"
        assert info.get_youtube_video_description() == "The description"
        # It stops at </head>; the two megabytes of body are not read.
        assert len(info.page) < 1000000

    def test_a_youtube_title_drops_the_page_suffix(self, reply):
        info = reply(
            "<html><head><title>A Video - YouTube</title></head></html>",
            "https://www.youtube.com/watch?v=x",
        )
        assert info.get_youtube_video_title() == "A Video"

    def test_a_youtube_title_prefers_the_video_meta(self, reply):
        info = reply(
            "<html><head><title>Page - YouTube</title>"
            '<meta property="og:title" content="The Video"></head></html>',
            "https://www.youtube.com/watch?v=x",
        )
        assert info.get_youtube_video_title() == "The Video"

    def test_a_youtube_shell_page_asks_oembed_for_the_name(self, monkeypatch):
        """
        YouTube sometimes serves a page with an empty title (" - YouTube") and
        no metadata. oEmbed still knows the video.
        """
        url = "https://www.youtube.com/watch?v=jNQXAC9IVRw"

        class _Json:
            ok = True

            def json(self):
                return {
                    "title": "Me at the zoo",
                    "author_name": "jawed",
                    "thumbnail_url": "https://img/zoo.jpg",
                }

        calls = []

        def fake_get(target, **kwargs):
            calls.append(target)
            if "oembed" in target:
                return _Json()
            return _Reply(
                "<html><head><title> - YouTube</title></head><body></body></html>"
            )

        import blissflixx.chanutils.url as url_module

        monkeypatch.setattr(url_module.requests, "get", fake_get)
        info = UrlInfo(url)
        assert info.get_youtube_video_title() == "Me at the zoo"
        assert info.get_youtube_video_channel() == "jawed"
        assert info.get_youtube_video_thumbnail() == "https://img/zoo.jpg"
        # One answer serves the title, the channel and the thumbnail.
        assert sum(1 for call in calls if "oembed" in call) == 1

    def test_a_youtube_page_with_no_metadata_returns_nothing(self, reply):
        """A consent page or a removed video is not a traceback."""
        info = reply(
            "<html><head><title>A Video</title></head><body></body></html>",
            "https://www.youtube.com/watch?v=x",
        )
        assert info.get_youtube_video_length() is None
        assert info.get_youtube_video_channel() is None
        assert info.get_youtube_video_publish_date() is None
        assert info.get_youtube_video_thumbnail() is None
        assert info.get_youtube_video_description() is None


class TestPlayUrl:
    @pytest.fixture
    def no_page(self, monkeypatch):
        """A reply with no title, as a stream's is."""

        class _Info:
            def __init__(self, url):
                pass

            def get_html_title(self):
                return None

        monkeypatch.setattr(playlink, "UrlInfo", _Info)

    def test_a_stream_is_named_after_its_path(self, no_page):
        items = playlink.item(PLAYLIST)
        assert items[0]["title"] == "index.m3u8"
        assert items[0]["url"] == PLAYLIST

    def test_a_url_that_does_not_answer_is_a_message_not_a_traceback(self, monkeypatch):
        def _boom(url):
            raise requests.ConnectionError("no route to host")

        monkeypatch.setattr(playlink, "UrlInfo", _boom)
        with pytest.raises(ApiError) as exc:
            playlink.item(PLAYLIST)
        assert "Could not fetch" in str(exc.value)
        assert exc.value.status == ApiError._SERVICE_UNAVAILABLE

    def test_a_youtube_page_without_metadata_still_makes_an_item(self, monkeypatch):
        """
        The reported failure: the duration node was missing and the attribute
        error came back as a 500. Missing details must simply be omitted.
        """

        class _Info:
            def __init__(self, url):
                pass

            def get_html_title(self):
                return "A Video"

            def get_youtube_video_title(self):
                return "A Video"

            def get_youtube_video_length(self):
                return None

            def get_youtube_video_channel(self):
                return None

            def get_youtube_video_publish_date(self):
                return None

            def get_youtube_video_thumbnail(self):
                return None

            def get_youtube_video_description(self):
                return None

        monkeypatch.setattr(playlink, "UrlInfo", _Info)
        items = playlink.item("https://www.youtube.com/watch?v=x")
        assert items[0]["title"] == "A Video"
        assert "subtitle" not in items[0]
        # Even with no metadata, the video id still names a thumbnail.
        assert items[0]["img"] == "https://i.ytimg.com/vi/x/hqdefault.jpg"

    def test_a_youtube_shell_page_gets_its_real_title(self, monkeypatch):
        url = "https://www.youtube.com/watch?v=jNQXAC9IVRw"

        class _Json:
            ok = True

            def json(self):
                return {
                    "title": "Me at the zoo",
                    "author_name": "jawed",
                    "thumbnail_url": "https://img/zoo.jpg",
                }

        def fake_get(target, **kwargs):
            if "oembed" in target:
                return _Json()
            return _Reply(
                "<html><head><title> - YouTube</title></head><body></body></html>"
            )

        import blissflixx.chanutils.url as url_module

        monkeypatch.setattr(url_module.requests, "get", fake_get)
        item = playlink.item(url)[0]
        assert item["title"] == "Me at the zoo"
        assert item["img"] == "https://img/zoo.jpg"
        # oEmbed has no duration or date; the channel is all there is.
        assert item["subtitle"] == "jawed"

    def test_a_youtube_item_always_gets_a_thumbnail(self, monkeypatch):
        class _Info:
            def __init__(self, url):
                pass

            def get_youtube_video_title(self):
                return "A Video"

            def get_youtube_video_length(self):
                return None

            def get_youtube_video_channel(self):
                return None

            def get_youtube_video_publish_date(self):
                return None

            def get_youtube_video_thumbnail(self):
                return None

            def get_youtube_video_description(self):
                return None

        monkeypatch.setattr(playlink, "UrlInfo", _Info)
        item = playlink.item("https://www.youtube.com/watch?v=abc123")[0]
        assert item["img"] == "https://i.ytimg.com/vi/abc123/hqdefault.jpg"

    def test_only_the_youtube_parts_that_exist_are_joined(self, monkeypatch):
        class _Info:
            def __init__(self, url):
                pass

            def get_html_title(self):
                return "A Video"

            def get_youtube_video_title(self):
                return "A Video"

            def get_youtube_video_length(self):
                return "4:13"

            def get_youtube_video_channel(self):
                return None

            def get_youtube_video_publish_date(self):
                return "2020-01-02"

            def get_youtube_video_thumbnail(self):
                return "https://img/x.jpg"

            def get_youtube_video_description(self):
                return "Description"

        monkeypatch.setattr(playlink, "UrlInfo", _Info)
        item = playlink.item("https://www.youtube.com/watch?v=x")[0]
        assert item["subtitle"] == "4:13 - 2020-01-02"
        assert item["img"] == "https://img/x.jpg"
        assert item["synopsis"] == "Description"

    def test_a_page_keeps_its_title(self, monkeypatch):
        class _Info:
            def __init__(self, url):
                pass

            def get_html_title(self):
                return "Some Page"

        monkeypatch.setattr(playlink, "UrlInfo", _Info)
        assert playlink.item("http://example.com/")[0]["title"] == "Some Page"
