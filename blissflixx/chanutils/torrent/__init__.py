"""
Torrent urls, as the interface and the player handle them.

A row's url is a magnet or a .torrent link, and the index of a file inside the
torrent travels as ``bf_torr_idx`` in the query. The file list itself is not
parsed here: ``bt_serve.py`` fetches it from the swarm with libtorrent, which
also works for magnets -- there is no .torrent file to parse in that case.
"""

import urllib.parse


def subtitle(size, seeds, peers):
    subtitle = "Size: " + str(size)
    subtitle = subtitle + ", Seeds: " + str(seeds)
    subtitle = subtitle + ", Peers: " + str(peers)
    return subtitle


def is_torrent(url):
    obj = urllib.parse.urlparse(url)
    if obj.path.endswith(".torrent") or url.startswith("magnet:"):
        return True
    # A channel can hand out its own download endpoint with the file index
    # already attached -- YTS's /torrent/download/<hash>?bf_torr_idx=-1 -- which
    # is a torrent row even though the path has no .torrent in it.
    return torrent_idx(url) is not None


def torrent_idx(url):
    obj = urllib.parse.urlparse(url)
    idx = None
    if obj.query:
        params = urllib.parse.parse_qs(obj.query)
        if "bf_torr_idx" in params:
            idx = params["bf_torr_idx"][0]
    if idx is not None:
        idx = int(idx)
    return idx


def is_main(url):
    return torrent_idx(url) == -1
