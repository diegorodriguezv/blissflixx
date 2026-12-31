"""Reading the title and metadata out of a page, for the player."""

import lxml.html
import requests

from .format import convert_date, convert_duration
from .http import _TIMEOUT


class UrlInfo:
    #: How much of a reply is read. This is asked for a page title, and the same
    #: box takes a stream -- an .m3u8, an .mp4 -- where there is no title at the
    #: top of it. Reading all of a film to look for one is not happening.
    MAX_BYTES = 512 * 1024

    #: YouTube's head outgrew the ordinary cap. In December 2026 its meta tags
    #: (title, duration, author, date, image) sit around 840KB into the page,
    #: behind a large block of initial data, so a 512KB read saw none of them
    #: and the Play URL box failed with "NoneType has no attribute get". The
    #: head ends at about 844KB; reading stops at </head> or this cap,
    #: whichever comes first, so the rest of the page is not fetched.
    YOUTUBE_MAX_BYTES = 4 * 1024 * 1024

    #: Size of one read while looking for the end of the head.
    READ_CHUNK = 64 * 1024

    def __init__(self, url):
        self.url = url
        # A streamed read with a timeout, for the same two reasons: the reply
        # may be a film, and a host that never answers must not hold the page.
        with requests.get(url, timeout=_TIMEOUT, stream=True) as r:
            self.page = self._read_head(r.raw, self._limit(url))
        # An empty reply has no title either; lxml refuses to parse one.
        self.tree = lxml.html.fromstring(self.page if self.page else b"<html></html>")

    @classmethod
    def _limit(cls, url):
        lower = (url or "").lower()
        if "youtube.com/" in lower or "youtu.be/" in lower:
            return cls.YOUTUBE_MAX_BYTES
        return cls.MAX_BYTES

    @classmethod
    def _read_head(cls, raw, limit):
        """Read up to the end of the document head, or the byte cap."""
        data = b""
        tail = b""
        while len(data) < limit:
            chunk = raw.read(
                min(cls.READ_CHUNK, limit - len(data)), decode_content=True
            )
            if not chunk:
                break
            data += chunk
            # </head> can straddle a chunk boundary. Keep its six possible
            # leading bytes from the previous chunk.
            if b"</head>" in (tail + chunk).lower():
                break
            tail = chunk[-6:]
        return data

    @staticmethod
    def _content(node):
        if node is None:
            return None
        return node.get("content")

    def get_html_title(self):
        # The raw <title> text is returned undecoded. This has been changed
        # three times and the current behaviour is the one that works:
        #   d92a9d1  plain text
        #   5fd8537  .encode("latin-1").decode("utf-8)")   <- mojibake hack, buggy
        #   18cc444  html.unescape(text), but then returned the undecoded text
        # html.unescape is still the right call for an "&amp;" in a title, but
        # it was tried and did not fix the reported problem, so returning the
        # decoded form is left as a deliberate decision rather than an
        # accident. Only caller is blissflixx/api/playlink.py, which shows the title
        # in the player.
        #
        # That caller also takes a stream, and a stream has no <title> in it at
        # all: an .m3u8 starts with #EXTM3U. None says so, and playlink names
        # the item from its URL -- this used to index straight through the
        # missing node, which made pasting a stream URL a 500.
        node = self.tree.find(".//title")
        if node is None or not node.text:
            return None
        # decoded = html.unescape(text)
        return node.text

    def get_youtube_video_description(self):
        return self._content(self.tree.find(".//meta[@property='og:description']"))

    def get_youtube_video_thumbnail(self):
        return self._content(self.tree.find(".//meta[@property='og:image']"))

    def get_youtube_video_publish_date(self):
        value = self._content(self.tree.find(".//meta[@itemprop='datePublished']"))
        if not value:
            return None
        try:
            return convert_date(value)
        except (TypeError, ValueError):
            return None

    def get_youtube_video_length(self):
        """
        Returns youtube video length in the format minute(s): seconds from the url
        """
        value = self._content(self.tree.find(".//meta[@itemprop='duration']"))
        if not value:
            return None
        try:
            return convert_duration(value)
        except (AttributeError, TypeError, ValueError):
            return None

    def get_youtube_video_channel(self):
        return self._content(
            self.tree.find(".//span[@itemprop='author']/link[@itemprop='name']")
        )
