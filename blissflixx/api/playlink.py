import os
import urllib.parse

import requests

from ..chanutils import UrlInfo
from ..chanutils.torrent import is_torrent
from ..playitem import PlayItem, PlayItemList
from .common import ApiError
from .torrent import set_torridx

MAX_TITLE_LEN = 100


def _youtube_id(link):
    """The video id in a YouTube URL, when it names one."""
    parsed = urllib.parse.urlparse(link)
    host = parsed.netloc.lower()
    if host.endswith("youtu.be"):
        return parsed.path.strip("/").split("/")[0] or None
    if "youtube.com" in host:
        query = urllib.parse.parse_qs(parsed.query)
        if query.get("v"):
            return query["v"][0]
        parts = parsed.path.strip("/").split("/")
        if len(parts) >= 2 and parts[0] in ("shorts", "live", "embed", "v"):
            return parts[1]
    return None


def _link_title(link):
    """
    A name for a link that has no page title of its own.

    The Play URL box takes a stream as readily as a page, and a stream has no
    <title> to read: an .m3u8 begins with #EXTM3U. Its last path segment is what
    was pasted, and is what the person will recognise in the list.
    """
    path = urllib.parse.urlparse(link).path.rstrip("/")
    return urllib.parse.unquote(os.path.basename(path)) or link


def item(link=None):
    if not link:
        raise ApiError("Item URL must be defined")
    results = PlayItemList()
    lowercase_link = link.lower()
    youtube = lowercase_link.startswith("http") and (
        "youtube.com/" in lowercase_link or "youtu.be/" in lowercase_link
    )
    if link.lower().startswith("http"):
        try:
            info = UrlInfo(link)
        except requests.RequestException as exc:
            raise ApiError(
                "Could not fetch that URL: " + str(exc),
                ApiError._SERVICE_UNAVAILABLE,
            )
        if youtube:
            title = (
                info.get_youtube_video_title() or _youtube_id(link) or _link_title(link)
            )
        else:
            title = info.get_html_title() or _link_title(link)
    else:
        title = link
    if len(title) > MAX_TITLE_LEN:
        title = title[:MAX_TITLE_LEN] + "..."
    subtitle = None
    img = "/img/icons/file-o.svg"
    synopsis = None
    if youtube:
        # Any of these can be absent: a consent page, a video YouTube no longer
        # serves, or a page whose metadata moved past what was read. They are
        # displayed details, not reasons to fail the paste.
        parts = [
            info.get_youtube_video_length(),
            info.get_youtube_video_channel(),
            info.get_youtube_video_publish_date(),
        ]
        subtitle = " - ".join(part for part in parts if part) or None
        img = info.get_youtube_video_thumbnail()
        if not img:
            # Every public video has this still, even when the page and oEmbed
            # both came back without one; the id is in the URL we were given.
            video_id = _youtube_id(link)
            if video_id:
                img = "https://i.ytimg.com/vi/%s/hqdefault.jpg" % video_id
        img = img or "/img/icons/file-o.svg"
        synopsis = info.get_youtube_video_description()
    if is_torrent(link):
        link = set_torridx(link)
    results.add(
        PlayItem(title, img, link, subtitle=subtitle, synopsis=synopsis, subs={})
    )
    return results.to_dict()
