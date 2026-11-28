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

    def __init__(self, url):
        self.url = url
        # A streamed read with a timeout, for the same two reasons: the reply
        # may be a film, and a host that never answers must not hold the page.
        with requests.get(url, timeout=_TIMEOUT, stream=True) as r:
            self.page = r.raw.read(self.MAX_BYTES, decode_content=True)
        # An empty reply has no title either; lxml refuses to parse one.
        self.tree = lxml.html.fromstring(self.page if self.page else b"<html></html>")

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
        return self.tree.find(".//meta[@property='og:description']").get("content")

    def get_youtube_video_thumbnail(self):
        return self.tree.find(".//meta[@property='og:image']").get("content")

    def get_youtube_video_publish_date(self):
        return convert_date(
            self.tree.find(".//meta[@itemprop='datePublished']").get("content")
        )

    def get_youtube_video_length(self):
        """
        Returns youtube video length in the format minute(s): seconds from the url
        """
        return convert_duration(
            self.tree.find(".//meta[@itemprop='duration']").get("content")
        )

    def get_youtube_video_channel(self):
        return self.tree.find(".//span[@itemprop='author']/link[@itemprop='name']").get(
            "content"
        )
