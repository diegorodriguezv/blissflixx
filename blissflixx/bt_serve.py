#!/usr/bin/env python3
"""Serve one file out of a torrent over HTTP, fetching only what is read.

blissflixx/player/ltproc.py starts this with the system python, on purpose:
`libtorrent` has an aarch64 wheel for the virtualenv but none for armv7l, so
the supported 32-bit install cannot get it from pip and uses the
python3-libtorrent system package. This file is therefore started by path, not
as a module, and imports only the standard library and libtorrent -- it never
needs the application package. It is the torrent source for the pipeline: one
line when it can serve, a status line every couple of seconds, and the file
itself over HTTP.

Why an HTTP layer of our own: a torrent file is mostly holes, and a reader that
reads into a hole gets zeroes rather than an error. Reads block until the pieces
they touch are on disk, and every blocked read says which pieces are wanted now,
so libtorrent spends the connection on those and on nothing else. A 1.9GB file
then costs the bytes that were read, not the bytes it contains: measured on a
Pi 3, a play 60 pieces in had fetched 120MB, and a seek cost the pieces it
landed in.

Two traps this code is shaped around, both measured:

- File priorities are applied on libtorrent's client thread. Piece priorities
  set before that lands are overwritten, the torrent decides it wants nothing,
  drops to "finished", sheds its peers and serves nothing -- which reads exactly
  like a swarm that has no peers for you. Everything here waits until the crop
  is observable before asking for a piece.
- A piece is complete in the disk cache before it is on disk, so reading the
  file directly can return the hole. Pieces are read with read_piece(), which
  goes through the same disk layer, and are handed out as the alert's buffer.
"""

import argparse
import faulthandler
import json
import os
import re
import signal
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

#: Pieces kept urgent ahead of the reader. Eight is about 15MB on a 1080p film
#: and measured enough to stay ahead of playback (delivered 1.3MB/s against a
#: 0.35MB/s film) while keeping the swarm interested: peers climbed to 88 with
#: only this window ever wanted.
WINDOW = 8

#: Pieces past the urgent window kept at low priority. They are the ones the
#: reader asks for next, and wanting them is what stops the torrent reporting
#: "finished" between reads. A finished torrent drops its swarm, and finding it
#: again costs seconds: measured, peers fell from 21 to 4 at the moment the
#: opening window completed, just as the player wanted more.
LOW_AHEAD = 4

#: How often the stage is told what is happening. Two seconds is fast enough for
#: a stall warning and slow enough to cost nothing.
STATUS_EVERY = 2

#: How long without a byte going to the reader before the play is treated as
#: paused and the rest of the film is fetched in the background. Long enough
#: that a seek, or a piece the swarm is slow to produce, is not mistaken for a
#: pause; short enough that a real pause starts filling the card.
PREFETCH_AFTER = 60

#: How often the pause decision is revisited.
PREFETCH_EVERY = 5

#: Seconds to wait for metadata before giving up. Zero waits for ever: a poorly
#: seeded torrent may take any time, and the person asked for that wait rather
#: than a timeout. The bar keeps counting; only stopping ends it.
METADATA_TIMEOUT = 0

#: How long to wait for the file-priority crop to be observable.
CROP_TIMEOUT = 5.0

#: How long a generic torrent error waits for the file error that names the
#: file it is about. libtorrent emits the two together, generic first.
PENDING_GRACE = 1.0

#: How many times the playing file's storage may be rechecked before the stage
#: gives up. A subtitle read must not count against this; see Alerts.
MAX_FILM_RECHECKS = 3

#: Resume data is written periodically as well as on the way out, because the
#: pipeline gives a stopping stage three seconds before SIGKILL.
RESUME_EVERY = 30

#: Resume data on the way out: inside the kill's grace period, with margin.
RESUME_GRACE = 2.0

#: Where the metadata and resume data for a torrent are kept. Inside the buffer
#: so that everything about a torrent is in one place, and hidden so that the
#: buffer still reads as a list of downloads.
RESUME_DIR = ".bf-torrent"

# A native crash (libtorrent, the C++ underneath the bindings) otherwise leaves
# nothing but "Process exit: -11": no line, no file, no thread. With this, the
# signal handler prints every Python thread's stack to stderr, which the stage
# logs, so the next one can be read instead of guessed at.
faulthandler.enable()

TAG = "bf-bt: "
STATUS_TAG = "bf-status: "
#: The file list, for the page that shows what a torrent carries. One line of
#: JSON rather than the fixed columns the old source printed: the caller parses
#: it, not a screen.
FILES_TAG = "bf-files: "


class Unsatisfiable(Exception):
    """A Range header that asks for bytes the file does not have."""


# --------------------------------------------------------------------------
# Pieces of logic worth testing without a swarm or a libtorrent install.


def parse_range(header, size):
    """
    The byte range a Range header asks for, inclusive.

    None means "the whole thing": no header, or one we do not understand, which
    HTTP says to answer with the whole entity. Unsatisfiable means the range is
    past the end, which has to be a 416: it is how the player learns the size.
    VLC asks for a range that starts at the length, and a server that answers
    200 to that streams a film it should have described in one line.
    """
    if not header:
        return None
    header = header.strip()
    if not header.lower().startswith("bytes="):
        return None
    spec = header.split("=", 1)[1].split(",")[0].strip()
    if "-" not in spec:
        return None
    first, last = (part.strip() for part in spec.split("-", 1))
    try:
        if not first:
            count = int(last)
            if count <= 0:
                raise Unsatisfiable(spec)
            return max(0, size - count), size - 1
        start = int(first)
        end = size - 1 if not last else min(int(last), size - 1)
    except ValueError:
        return None
    if start >= size or end < start:
        raise Unsatisfiable(spec)
    return start, end


def read_spans(file_start, file_size, piece_length, start, end):
    """
    The pieces a read of one file touches, and what to take from each.

    Yields (piece, offset inside the piece, length). The file's own byte offset
    is not the torrent's: in a pack, episode two starts in the middle of the
    torrent and usually in the middle of a piece, so a read at its byte 0 is
    somewhere else entirely in the piece map. Treating the two as the same
    served a pack's second episode out of its first episode's pieces -- and
    blocked for ever, because those pieces were not wanted.
    """
    stop = file_start + min(end, file_size - 1) + 1
    pos = file_start + start
    while pos < stop:
        piece = pos // piece_length
        piece_start = piece * piece_length
        chunk = min(stop, piece_start + piece_length, file_start + file_size) - pos
        yield piece, pos - piece_start, chunk
        pos += chunk


def checking_percent(state, have_pieces, total_pieces):
    """
    How far a hash check has got, or None when none is running.

    A check is the one long wait with nothing on screen: no peers, no bytes of
    the film, just the card being read. libtorrent counts the pieces it has
    verified as it goes, so the piece count is the progress.
    """
    if not state.startswith("checking_files") or not total_pieces:
        return None
    return min(100, int(have_pieces * 100 / total_pieces))


def window_for(piece, last_piece, width=WINDOW):
    """The pieces to keep urgent while the reader is at piece."""
    lo = max(0, min(piece, last_piece))
    return lo, min(last_piece, lo + width - 1)


def window_within(piece, first_piece, last_piece, width=WINDOW):
    """
    The pieces to keep urgent, clamped to one file.

    A pack's episodes are contiguous in the piece map, so a window that runs
    past the episode being played fetches the next one. Measured on a 10-episode
    pack: the player read the episode's last piece, where its cues are, and the
    window pulled 36MB of the following episode. The window belongs to the file.
    """
    lo = max(first_piece, min(piece, last_piece))
    return lo, min(last_piece, lo + width - 1)


#: What looks like the film when the play did not name a file. The same list as
#: blissflixx/api/torrent.py, which cannot be imported here: this runs under the system
#: interpreter and reads only the standard library and libtorrent.
VIDEO_EXTS = (".mkv", ".mp4", ".avi", ".m4v", ".mov", ".webm", ".ts", ".m2ts")

#: Episode markers used to pick the "first" episode in a season/TV pack.
_EPISODE_RE = re.compile(r"[sS](\d{1,2})[ ._-]?[eE](\d{1,3})")
_EPISODE_ALT_RE = re.compile(r"(?<!\d)(\d{1,2})x(\d{1,3})(?!\d)")
_SAMPLE_RE = re.compile(r"(^|[\\/\._\-\s\[\(])sample([\\/\._\-\s\]\)]|$)", re.IGNORECASE)
# Bonus/supplementary content: de-prioritize when choosing "first/obvious" to play.
_EXTRA_RE = re.compile(
    r"(^|[\\/\._\-\s\[\(])(extras?|bonus|specials?|special[ ._-]?features?|featurettes?|behind[ ._-]?the[ ._-]?scenes?|deleted[ ._-]?scenes?|interviews?|trailers?|outtakes?|bloopers?|making[ ._-]?of)([\\/\._\-\s\]\)]|$)",
    re.IGNORECASE,
)


def _natural_key(text):
    """Numeric-aware sort key for paths/names (1, 2, 10)."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text or "")]


def _episode_key(path):
    """(season, episode) for a video path/name, or None if not marked."""
    name = path or ""
    for rx in (_EPISODE_RE, _EPISODE_ALT_RE):
        m = rx.search(name)
        if m:
            try:
                return (int(m.group(1)), int(m.group(2)))
            except (TypeError, ValueError):
                pass
    # Verbose form: "Season 1 Episode 02" / "Season 1 Ep 2".
    m = re.search(
        r"Season[ ._-]?(\d{1,2}).*?(?:Episode|Ep)[ ._-]?(\d{1,3})",
        name,
        re.IGNORECASE,
    )
    if m:
        try:
            return (int(m.group(1)), int(m.group(2)))
        except (TypeError, ValueError):
            pass
    # Fallback: combine a season folder marker with an episode-only filename (E01).
    m_season = re.search(r"[sS](\d{1,2})(?![eE\d])", name)
    m_ep = re.search(r"(?<![a-zA-Z0-9])[eE](\d{1,3})(?!\d)", os.path.basename(name))
    if m_season and m_ep:
        try:
            return (int(m_season.group(1)), int(m_ep.group(1)))
        except (TypeError, ValueError):
            pass
    return None


def _is_sample(path):
    name = os.path.basename(path or "")
    return bool(_SAMPLE_RE.search(name) or _SAMPLE_RE.search(path or ""))


_EXTRA_DIR_RE = re.compile(
    r"^(extras?|bonus|specials?|special[ ._-]?features?|featurettes?|behind[ ._-]?the[ ._-]?scenes?|deleted[ ._-]?scenes?|interviews?|trailers?|outtakes?|bloopers?|samples?|making[ ._-]?of)$",
    re.IGNORECASE,
)


def _is_extra(path):
    """Bonus/supplementary content (extras, trailers, featurettes, etc.)."""
    p = (path or "").replace("\\", "/")
    parts = [x for x in p.split("/") if x]
    name = parts[-1] if parts else ""
    # Directory components indicate extras; skip the torrent root folder name
    # (often includes collection text like "Extras in HD") to avoid false positives.
    dir_parts = parts[1:-1] if len(parts) > 2 else parts[:-1]
    for comp in dir_parts:
        c = comp.strip()
        if _EXTRA_DIR_RE.match(c) or re.search(r"\bextras?\b", c, re.IGNORECASE) and re.search(r"^(extras?|bonus disc|special features?)\b", c, re.IGNORECASE):
            return True
    # Filename-level bonus markers (e.g. "Trailer", "Featurette", "Extra 1" in extras dirs caught above,
    # but also standalone bonus files).
    if re.search(r"(^|[\\/\._\-\s\[\(])(trailer|featurette|behind[ ._-]?the[ ._-]?scenes|deleted[ ._-]?scene|interview|outtake|blooper|making[ ._-]?of|sample)([\\/\._\-\s\]\)]|$)", name, re.IGNORECASE):
        return True
    return False


def pick_main(files):
    """
    The file to play when the play did not name one.

    A torrent row carries bf_torr_idx=-1, which means "play this". Best-effort:
    pick the first/most obvious playable video (earliest episode for TV packs,
    natural name order for collections), rather than the largest file. The
    largest video/file remains a fallback for ambiguous or non-video torrents.
    """
    count = files.num_files()
    videos = []
    fallback = None
    fallback_size = -1
    for index in range(count):
        try:
            name = files.file_path(index)
            size = int(files.file_size(index))
        except Exception:
            continue
        if size > fallback_size:
            fallback, fallback_size = index, size
        if size <= 0:
            continue
        if os.path.splitext(name)[1].lower() in VIDEO_EXTS:
            videos.append((index, name, size))

    if videos:
        # Prefer non-sample videos when available.
        non_sample = [v for v in videos if not _is_sample(v[1])]
        base = non_sample if non_sample else videos
        # De-prioritize extras/bonus content when there are better candidates.
        non_extra = [v for v in base if not _is_extra(v[1])]
        candidates = non_extra if non_extra else base
        # If episode markers exist, the obvious first is the earliest episode.
        # Prefer episodic files over non-episodic (e.g. extras without SxxEyy).
        with_ep = [(v, _episode_key(v[1])) for v in candidates]
        episodic = [(v, k) for v, k in with_ep if k is not None]
        if episodic:
            chosen = min(episodic, key=lambda vk: (vk[1][0], vk[1][1], _natural_key(vk[0][1]), vk[0][0]))[0]
            return chosen[0]
        if any(k is not None for v, k in [(v, _episode_key(v[1])) for v in base]):
            # Candidates had no episodic files (e.g. all extras) but the pack does;
            # fall back to earliest episodic file overall.
            all_ep = [(v, _episode_key(v[1])) for v in base if _episode_key(v[1]) is not None]
            if all_ep:
                chosen = min(all_ep, key=lambda vk: (vk[1][0], vk[1][1], _natural_key(vk[0][1]), vk[0][0]))[0]
                return chosen[0]
        # Otherwise, first by natural path/name order.
        chosen = min(candidates, key=lambda v: (_natural_key(v[1]), v[0]))
        return chosen[0]

    if fallback is not None:
        return fallback
    return 0


def pick_file(count, wanted):
    """
    Which file to play, and whether the request had to be overruled.

    An index out of range is a saved play whose file list changed under it, or a
    pack whose index was written by a different client. Playing the first file
    is what the old source did when it could not find the one asked for, and it
    is better than serving nothing.

    A negative or missing index is not this function's business: App asks
    pick_main() for those.
    """
    if wanted is None or wanted < 0:
        return 0, False
    if wanted >= count:
        return 0, True
    return wanted, False


def source_url(source):
    """
    The torrent URL without the application's own marker.

    A .torrent URL reaches this stage as ".../film.torrent?bf_torr_idx=2": the
    query says which file inside the torrent to play, and a plain file server
    answers 404 to it. Only our own parameter is removed; anything else in the
    query is the URL's business.
    """
    parts = urllib.parse.urlsplit(source)
    if not parts.query:
        return source
    kept = [
        (key, value)
        for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        if key != "bf_torr_idx"
    ]
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(kept), parts.fragment)
    )


#: Public torrent hosts front their files with a WAF that answers 403 to
#: Python-urllib's default User-Agent. EliteTorrent does exactly that: the same
#: .torrent is 403 with "Python-urllib/3.13" and 200 with a browser's UA. The
#: request has to introduce itself as a browser, or a play that worked from the
#: channel's page fails at the first byte.
_TORRENT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Accept": "application/x-bittorrent,application/octet-stream,*/*",
}


def _ascii_url(url):
    """
    The URL as an ASCII URI.

    A .torrent can be named with a typographic character -- DivxTotal's
    "Ted-Lasso-4×03.mp4.torrent" uses a multiplication sign -- and
    http.client encodes the request line as ASCII. Without this the fetch dies
    with UnicodeEncodeError before any request is sent. Percent escapes already
    in the URL are kept, so this is safe to apply to an encoded URL too.
    """
    parts = urllib.parse.urlsplit(url)
    netloc = parts.netloc
    if any(ord(char) > 127 for char in netloc):
        netloc = netloc.encode("idna").decode("ascii")
    path = urllib.parse.quote(parts.path, safe="/%:@!$&'()*+,;=-._~")
    query = urllib.parse.quote(parts.query, safe="=&%:@!$'()*+,;/?-._~")
    fragment = urllib.parse.quote(parts.fragment, safe="")
    return urllib.parse.urlunsplit(
        (parts.scheme, netloc, path, query, fragment)
    )


def torrent_request(source):
    """The request used to fetch a .torrent, marker stripped and UA set."""
    return urllib.request.Request(
        _ascii_url(source_url(source)), headers=_TORRENT_HEADERS
    )


def top_entry(path):
    """
    The buffer entry a torrent-relative path lives in.

    The space check deletes whole entries and takes the one being played by
    name, so a pack must yield the folder and not the episode: deleting the
    folder would delete the film that is running.
    """
    parts = path.replace("\\", "/").split("/")
    return parts[0] if parts else ""


def resume_names(buffer_dir, info_hash):
    """Where the .torrent and its resume data live for one torrent."""
    base = os.path.join(buffer_dir, RESUME_DIR)
    return (
        os.path.join(base, info_hash + ".torrent"),
        os.path.join(base, info_hash + ".fastresume"),
    )


def hash_text(hashes):
    """An info_hash_t, v1 preferred, as hex for use in a file name."""
    return str(hashes.v1) if hashes.has_v1() else str(hashes.v2)


#: The priority a file that must be written in place is given. 4 is
#: libtorrent's default: definitely wanted, but not top priority. Low (1) is
#: not usable here -- with another file in the torrent skipped, libtorrent
#: leaves the low-priority file's pieces at 0, so "wanted" and "not wanted"
#: look the same and the crop can never be observed.
WANTED = 4


def file_priorities(count, playing, subs):
    """
    Every file unwanted, except the one being played and the subtitles.

    The played file has to be *wanted* even though its pieces are controlled
    one by one: libtorrent stores pieces of a priority-zero file in a hidden
    part file instead of the film's own, so a film watched that way is never a
    file on the card. Prioritised pieces of a wanted file are written in place,
    as a sparse film, and a later play can see what is there.
    """
    priorities = [0] * count
    if 0 <= playing < count:
        priorities[playing] = WANTED
    for i in subs:
        if 0 <= i < count:
            priorities[i] = WANTED
    return priorities


def subtitle_pieces(count, ranges):
    """Wanted for the given (first, last) piece ranges, zero elsewhere."""
    priorities = [0] * count
    for first, last in ranges:
        for piece in range(max(0, first), min(count - 1, last) + 1):
            priorities[piece] = WANTED
    return priorities


def error_text(err):
    """A libtorrent error_code as words, or "" for success."""
    if err is None:
        return ""
    try:
        if err.value() == 0:
            return ""
    except AttributeError:
        return str(err)
    try:
        message = err.message()
    except Exception:
        message = ""
    return message or "error %d" % err.value()


def atomic_write(path, data):
    """Write a file in one step, creating the directory that holds it."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


# --------------------------------------------------------------------------
# Talking to libtorrent.


def load_libtorrent():
    try:
        import libtorrent
    except ImportError:
        print(
            TAG + "error libtorrent is not installed for " + sys.executable
            + "; run: sudo apt-get install python3-libtorrent",
            flush=True,
        )
        raise SystemExit(2)
    return libtorrent


def session_for(lt):
    """
    A session that finds peers and keeps its write cache small.

    The cache is RAM, and this box has learned what RAM used by a torrent costs:
    a verifier's page cache starved the display of contiguous memory and the
    picture failed to commit. 16MB held RSS at about 30MB in the measurements.
    """
    return lt.session(
        {
            "listen_interfaces": "0.0.0.0:0",
            "enable_dht": True,
            "enable_lsd": True,
            "enable_upnp": False,
            "enable_natpmp": False,
            # Only the categories this process acts on. all_categories also
            # turns on the log categories -- peer_log, dht_log, torrent_log,
            # block_progress -- which with a busy swarm is thousands of alerts a
            # second, all of them converted to Python objects and thrown away.
            # That loop is where the armhf build has crashed, and the log
            # categories are the ones nothing here reads. piece_progress is the
            # other high-volume category and nothing here reads it either:
            # read_piece_alert and save_resume_data_alert are storage.
            "alert_mask": (
                lt.alert.category_t.error_notification
                | lt.alert.category_t.storage_notification
            ),
            "cache_size": 16 * 1024 * 1024,
        }
    )


class Alerts(threading.Thread):
    """
    The one reader of the session's alerts.

    Two callers need them: a read waiting for read_piece_alert, and the stop
    path waiting for save_resume_data_alert. Letting either pop alerts itself
    loses the other's, and libtorrent does not repeat them.
    """

    def __init__(self, session, lt, playing_path=None):
        super().__init__(daemon=True)
        self.session = session
        self.lt = lt
        self.changed = threading.Condition()
        self.pieces = {}
        self.resume = None
        self.fatal = None
        #: The file the fatal error named, when it named one. A subtitle's
        #: error is not fatal to the film; the playing file's is.
        self.fatal_file = None
        #: A generic torrent error awaiting the file error that names its file.
        self.pending = None
        #: The last file error, for attributing the generic one that follows.
        self.last_file = None
        #: The last warning printed, so one broken file does not fill the log.
        self.last_warning = None
        self.playing_path = (
            os.path.normpath(playing_path) if playing_path else None
        )

    def run(self):
        while True:
            self.session.wait_for_alert(200)
            for alert in self.session.pop_alerts():
                try:
                    self.handle(alert)
                except Exception as exc:  # a broken alert must not stop the pump
                    print(TAG + "alert handler failed: %r" % (exc,), flush=True)

    def _is_playing(self, path):
        """Whether a storage error names the film being served."""
        if not path or not self.playing_path:
            return True
        return os.path.normpath(path) == self.playing_path

    def _warn(self, key, text):
        if key == self.last_warning:
            return
        self.last_warning = key
        # "warning", not "error": a storage error is recoverable -- the piece
        # is rechecked and re-fetched -- and the application treats any
        # "bf-bt: error" line as the play failing. Printing this as an error
        # would kill the play before the recovery could run, which is exactly
        # the bug this log line used to cause.
        print(TAG + "warning " + text, flush=True)

    def _storage_error(self, name, alert):
        """
        A file or torrent error: whose storage is unhappy, and how much it matters.

        libtorrent emits a file error naming the file, usually followed by a
        generic torrent error with the same message. A file that is not the
        film -- a subtitle under a missing Subs/ directory, say -- fails that
        request and nothing else: the play must not die for a subtitle. The
        film's own storage error is fatal, and the caller rechecks it.

        The order is generic-first, so a generic error is held for PENDING_GRACE
        until the file error that explains it arrives; only then is it treated
        as the film's.
        """
        message = error_text(getattr(alert, "error", None)) or alert.message()
        now = time.time()

        if name == "file_error_alert":
            path = getattr(alert, "file", None)
            self.last_file = (path, message, now)
            if path and not self._is_playing(path):
                with self.changed:
                    if self.pending and self.pending[0] == message:
                        self.pending = None
                        self.changed.notify_all()
                self._warn((path, message), "%s: %s" % (path, message))
                return
            path_text = message
        else:
            path = None
            recent = self.last_file
            if recent and recent[1] == message and now - recent[2] <= PENDING_GRACE:
                path = recent[0]
                if path and not self._is_playing(path):
                    self._warn((path, message), "%s: %s" % (path, message))
                    return
            if not self.fatal:
                with self.changed:
                    self.pending = (message, now)
                    self.changed.notify_all()
                return
            path_text = message

        with self.changed:
            self.pending = None
            first = message != self.fatal
            self.fatal = message
            self.fatal_file = path
            self.changed.notify_all()
        if first:
            self._warn(("fatal", message), path_text)

    def handle(self, alert):
        name = type(alert).__name__
        if name == "read_piece_alert":
            error = error_text(alert.error)
            with self.changed:
                self.pieces[int(alert.piece)] = error or alert.buffer
                self.changed.notify_all()
        elif name == "save_resume_data_alert":
            with self.changed:
                self.resume = self.lt.write_resume_data_buf(alert.params)
                self.changed.notify_all()
        elif name in ("file_error_alert", "torrent_error_alert"):
            self._storage_error(name, alert)

    def pending_expired(self):
        """Whether a generic error has waited long enough for its file error."""
        with self.changed:
            return (
                self.pending is not None
                and self.fatal is None
                and time.time() - self.pending[1] >= PENDING_GRACE
            )

    def promote_pending(self):
        """Treat a generic error with no file error as the film's."""
        with self.changed:
            if self.fatal or not self.pending:
                return
            message = self.pending[0]
            self.pending = None
            self.fatal = message
            self.fatal_file = None
            self.changed.notify_all()
        self._warn(("fatal", message), message)

    def clear_fatal(self):
        """Forget a storage error, after the torrent has been rechecked."""
        with self.changed:
            self.fatal = None
            self.fatal_file = None
            self.pending = None

    def read_piece(self, handle, piece, timeout=None):
        """
        The piece's bytes, read through the disk layer, or raise.

        No timeout by default: a piece from a poorly seeded swarm may take as
        long as it takes. The process is stopped as a whole, so a waiting read
        does not hold anything up that stopping would not already end.
        """
        with self.changed:
            self.pieces.pop(piece, None)
        handle.read_piece(piece)
        deadline = None if timeout is None else time.time() + timeout
        with self.changed:
            while piece not in self.pieces:
                if self.fatal:
                    raise IOError(self.fatal)
                if deadline is None:
                    self.changed.wait(0.5)
                    continue
                left = deadline - time.time()
                if left <= 0:
                    raise IOError("piece %d could not be read" % piece)
                self.changed.wait(min(left, 0.5))
            data = self.pieces.pop(piece)
        if isinstance(data, str):
            raise IOError(data)
        return data


class Window:
    """The pieces the reader is at, kept urgent, and the ones behind it dropped."""

    def __init__(self, handle, first_piece, last_piece, width=WINDOW):
        self.handle = handle
        self.first_piece = first_piece
        self.last_piece = last_piece
        self.width = width
        self.lock = threading.Lock()
        self.asked = set()
        self.low = set()
        self.at = None

    def want(self, piece):
        """Ask for the window around piece and block until piece is here."""
        with self.lock:
            self._slide(piece)
            # the piece actually being read is due now, whatever the window says
            self.asked.add(piece)
            self.handle.piece_priority(piece, 7)
            # _slide has just given this piece its deadline. Setting it again
            # is a second call into libtorrent at the moment the reader is
            # waiting, and the armhf build has crashed around here.
        while not self.handle.have_piece(piece):
            time.sleep(0.05)

    def ahead(self, piece):
        """Ask for the window around piece without waiting for it."""
        with self.lock:
            self._slide(piece)

    def span(self):
        with self.lock:
            if self.at is None:
                return None
            lo, hi = window_within(
                self.at, self.first_piece, self.last_piece, self.width
            )
            return [lo, hi]

    def _slide(self, piece):
        self.at = piece
        lo, hi = window_within(piece, self.first_piece, self.last_piece, self.width)
        for p in range(lo, hi + 1):
            if p in self.asked:
                continue
            self.asked.add(p)
            self.handle.piece_priority(p, 7)
            self.handle.set_piece_deadline(p, 300 + (p - lo) * 400)
        # A few pieces past the window at low priority: wanted, but never
        # urgent. See LOW_AHEAD.
        low_lo = hi + 1
        low_hi = min(hi + LOW_AHEAD, self.last_piece)
        for p in range(low_lo, low_hi + 1):
            if p in self.low:
                continue
            self.low.add(p)
            self.handle.piece_priority(p, 1)
        # A seek, or the player's probe at the end of the file, moves the
        # window; what it left behind is no longer worth a share of the line.
        # Pieces that did arrive are forgotten rather than released.
        for p in list(self.asked):
            if self.handle.have_piece(p):
                self.asked.discard(p)
            elif p < lo:
                self.asked.discard(p)
                self.handle.reset_piece_deadline(p)
                self.handle.piece_priority(p, 0)
        for p in list(self.low):
            if self.handle.have_piece(p):
                self.low.discard(p)
            elif p < low_lo or p > low_hi:
                self.low.discard(p)
                if p not in self.asked:
                    self.handle.piece_priority(p, 0)


class App:
    """The torrent, its files, and the reads being served from it."""

    def __init__(self, lt, session, handle, index, subs, save_dir=None):
        self.lt = lt
        self.session = session
        self.handle = handle
        self.save_dir = save_dir
        self.info = handle.torrent_file()
        self.piece_length = self.info.piece_length()
        self.last_piece = self.info.num_pieces() - 1
        self.files = self.info.files()
        if index is None or index < 0:
            self.index, self.clamped = pick_main(self.files), False
        else:
            self.index, self.clamped = pick_file(self.files.num_files(), index)
        self.subs = [i for i in subs if 0 <= i < self.files.num_files()]
        self.alerts = Alerts(session, lt, self.playing_path())
        # Started after the crop and prime; see main(). Handling alerts while
        # the file priorities are being applied is one of the two places this
        # armhf build has crashed.
        self.stopping = threading.Event()
        self.window = None
        self.started = time.time()
        self.metadata_after = None
        self.first_read_after = None
        #: When the last bytes went to the reader. A pause stops these, and the
        #: prefetch thread uses the gap to tell a pause from a slow piece.
        self.last_write_at = time.time()
        #: Whether the rest of the film is being fetched because nobody is
        #: reading. See start_prefetch() and _set_prefetch().
        self.prefetching = False
        self._prefetch_stop = threading.Event()
        self._prefetch_thread = None

    def size(self, index):
        return self.files.file_size(index)

    def playing_path(self):
        """The film's path on disk, for telling its storage errors apart."""
        if not self.save_dir:
            return None
        return os.path.join(self.save_dir, self.files.file_path(self.index))

    def name(self, index):
        return os.path.basename(self.files.file_path(index))

    def served_file(self):
        """The played file's share on disk, as the player's stage reports it."""
        progress = self.handle.file_progress()
        if self.index >= len(progress):
            return None
        length = self.size(self.index)
        present = int(progress[self.index])
        return {
            "length": length,
            "present": present,
            "percent": int(present * 100 / length) if length else 0,
        }

    def top_entry(self, index):
        """The buffer entry this file lives in: the film, or the pack's folder."""
        return top_entry(self.files.file_path(index))

    def offset_of(self, index):
        """Where a file starts inside the torrent's byte stream."""
        offset = 0
        for i in range(index):
            offset += self.files.file_size(i)
        return offset

    def first_piece(self, index):
        """The first piece a file occupies."""
        return self.offset_of(index) // self.piece_length

    def last_piece_of(self, index):
        """The last piece a file occupies; before the first for an empty file."""
        offset = 0
        for i in range(index + 1):
            offset += self.files.file_size(i)
        if self.files.file_size(index) == 0:
            return self.first_piece(index) - 1
        return min((offset - 1) // self.piece_length, self.last_piece)

    def crop(self):
        """
        Want the played file only by piece, the subtitles whole, nothing else.

        The file is left wanted and every piece of it is switched off, then the
        window switches on the pieces the reader is at. Zeroing the file's
        priority instead would be fewer calls, and would put the film in
        libtorrent's part file rather than on the card: see file_priorities.
        """
        # Clear whatever piece priorities the last session left in its resume
        # data first. They are runtime state -- the old window and deadlines --
        # and two things go wrong with them: the pieces they mark are fetched
        # before the ones this play wants, and the crop check below cannot tell
        # a restored 7 from the 1 it is waiting for, so every rewatch waited out
        # the whole CROP_TIMEOUT. Measured: 5.15s of a 5.7s start was this wait.
        self.handle.prioritize_pieces([0] * self.info.num_pieces())
        self.handle.prioritize_files(
            file_priorities(self.files.num_files(), self.index, self.subs)
        )
        # The crop lands on libtorrent's client thread. Asking for a piece
        # before it does gets the request overwritten by the crop, leaving a
        # torrent that wants nothing: see the note at the top of this file.
        first = self.first_piece(self.index)
        deadline = time.time() + CROP_TIMEOUT
        while time.time() < deadline:
            if self.handle.piece_priority(first) == WANTED:
                break
            time.sleep(0.05)
        # The played file is wanted, so its pieces are all on: switch every one
        # of them off again, leaving only the subtitles on, until the reader
        # says where it is. One call for all pieces rather than one per piece.
        started = time.time()
        self.handle.prioritize_pieces(
            subtitle_pieces(
                self.info.num_pieces(),
                [
                    (self.first_piece(i), self.last_piece_of(i))
                    for i in self.subs
                ],
            )
        )
        print(
            TAG + "pieces armed in %dms (%d-%d for file %d)"
            % ((time.time() - started) * 1000, first,
               self.last_piece_of(self.index), self.index),
            flush=True,
        )
        self.window = Window(
            self.handle, first, self.last_piece_of(self.index), WINDOW
        )

    def prime(self):
        """
        Ask for the opening pieces and the index at the end.

        The tail matters most: an MP4 whose index is at the end (no faststart)
        cannot start until the last piece is here, and a reader that has to ask
        for it blocks while nothing else is arriving. Asked for early and at
        moderate urgency it is usually there by the time the player wants it.
        """
        first = self.first_piece(self.index)
        last = self.last_piece_of(self.index)
        # One call, not one per opening piece: ahead(first) already wants the
        # whole window, first through first+WINDOW-1. A second ahead(first+1)
        # moves the window past first, and _slide deliberately deprioritizes
        # the piece it left behind -- which is the first piece, the one the
        # pre-serve wait is waiting for. The player's first read used to put it
        # back; now serving waits for it, so it has to stay wanted from here.
        self.window.ahead(first)
        # The index at the end of *this file*, not of the torrent: in a pack the
        # torrent's last piece belongs to the last episode, which nobody asked
        # for.
        self.handle.piece_priority(last, 7)
        self.handle.set_piece_deadline(last, 3000)

    def wait(self, index, piece):
        if index == self.index:
            self.window.want(piece)
            if self.first_read_after is None:
                self.first_read_after = time.time() - self.started
        else:
            # a subtitle: the whole file is wanted, make the piece being read due
            self.handle.piece_priority(piece, 7)
            self.handle.set_piece_deadline(piece, 0)
            while not self.handle.have_piece(piece):
                if self.stopping.is_set():
                    raise IOError("stopping")
                time.sleep(0.05)

    def stream(self, index, start, end, write):
        """Send bytes start..end of a file, blocking until each piece is here."""
        size = self.size(index)
        base = self.offset_of(index)
        for piece, in_piece, chunk in read_spans(
            base, size, self.piece_length, start, end
        ):
            self.wait(index, piece)
            data = self.alerts.read_piece(self.handle, piece)
            write(data[in_piece:in_piece + chunk])
            # The reader is still taking bytes. The prefetch thread uses this
            # clock: no writes for a while means paused, not merely slow.
            self.last_write_at = time.time()
            if self.stopping.is_set():
                raise IOError("stopping")

    def start_prefetch(self):
        """
        Watch for a pause, and fill the rest of the film while it lasts.

        Called once the stage is serving. The window is reader-driven, so a
        paused player asks for nothing and the torrent goes idle, sheds its
        peers and has to find them again on resume -- which is what made a
        film paused for days resume into a one-peer crawl. While nothing is
        being written to the reader, the rest of the file is wanted at low
        priority; the window stays urgent, so a resume is served first and the
        prefetch simply stops being useful.
        """
        # Serving may have taken a while; the pause clock starts now, not at
        # the play request, so the first read is not racing a prefetch.
        self.last_write_at = time.time()
        self._prefetch_thread = threading.Thread(
            target=self._prefetch_loop, name="bf-prefetch", daemon=True
        )
        self._prefetch_thread.start()

    def _prefetch_wanted(self, now=None):
        """Whether the reader has been quiet long enough to be a pause."""
        now = time.time() if now is None else now
        return now - self.last_write_at >= PREFETCH_AFTER

    def _prefetch_loop(self):
        while not self._prefetch_stop.wait(PREFETCH_EVERY):
            try:
                self._set_prefetch(self._prefetch_wanted())
            except Exception as exc:
                # The prefetch is an optimisation. A failure here must not
                # take down a stage that is otherwise serving the film.
                print(TAG + "prefetch: %s" % exc, flush=True)

    def _set_prefetch(self, on):
        """Want the rest of the film while paused; return to the window on read."""
        window = self.window
        if window is None:
            return
        span = window.span()
        if span is None:
            return
        first = self.first_piece(self.index)
        last = self.last_piece_of(self.index)
        if last < first:
            return
        _, high = span

        if on:
            if self.prefetching:
                return
            info = self.served_file()
            if info and info["percent"] >= 100:
                # Everything is here; there is nothing to fetch and no reason
                # to keep asking. The next pause checks again.
                return
            start = max(high + 1, first)
            with window.lock:
                for piece in range(start, last + 1):
                    if not self.handle.have_piece(piece):
                        self.handle.piece_priority(piece, 1)
                # Sequential, so what is fetched is the part after the reader,
                # which is the part a resume will want first.
                self.handle.set_sequential_download(True)
            self.prefetching = True
            print(
                TAG
                + "prefetch: no read for %ds, fetching the rest of the file"
                % PREFETCH_AFTER,
                flush=True,
            )
            return

        if not self.prefetching:
            return
        # Leave the window and its normal look-ahead alone; switch off only
        # what the pause added beyond them.
        low_end = min(high + LOW_AHEAD, last)
        with window.lock:
            self.handle.set_sequential_download(False)
            for piece in range(low_end + 1, last + 1):
                if not self.handle.have_piece(piece):
                    self.handle.piece_priority(piece, 0)
        self.prefetching = False
        print(TAG + "prefetch: reading again, back to the window", flush=True)

    def active_peers(self):
        """Peers actually sending something, which is what the panel calls active."""
        try:
            return sum(1 for peer in self.handle.peer_info() if peer.down_speed > 0)
        except Exception:
            return 0

    def status(self):
        st = self.handle.status()
        progress = self.handle.file_progress()
        files = []
        for i in range(self.files.num_files()):
            length = self.files.file_size(i)
            present = int(progress[i])
            files.append(
                {
                    "index": i,
                    "name": self.name(i),
                    "length": length,
                    "present": present,
                    "percent": int(present * 100 / length) if length else 0,
                }
            )
        return {
            "state": str(st.state),
            "checking": checking_percent(
                str(st.state), int(st.num_pieces), self.info.num_pieces()
            ),
            "peers": int(st.num_peers),
            "active_peers": self.active_peers(),
            "seeds": int(st.num_seeds),
            "speed": int(st.download_rate),
            # This run's traffic, not the file's total: total_done is the
            # torrent's have-bytes, which on a rewatch is the file already on
            # the card and would read as a download that has just happened.
            "downloaded": int(st.total_payload_download),
            "uploaded": int(st.total_payload_upload),
            "pieces": [int(st.num_pieces), self.info.num_pieces()],
            "files": files,
            "playing": self.index,
            "clamped": self.clamped,
            "window": self.window.span() if self.window else None,
            "tail": bool(self.handle.have_piece(self.last_piece)),
            "prefetch": bool(self.prefetching),
            "metadata_after": (
                round(self.metadata_after, 1) if self.metadata_after else None
            ),
            "first_read_after": (
                round(self.first_read_after, 1)
                if self.first_read_after is not None else None
            ),
            "uptime": int(time.time() - self.started),
        }

    def close(self):
        self.stopping.set()
        self._prefetch_stop.set()
        if self._prefetch_thread is not None and self._prefetch_thread.is_alive():
            self._prefetch_thread.join(timeout=1)


# --------------------------------------------------------------------------
# HTTP.


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "blissflixx-bt"

    @property
    def app(self):
        return self.server.app

    def log_message(self, fmt, *args):
        pass  # the stage logs what matters; one line per request is noise

    def do_HEAD(self):
        self.serve(write=None)

    def do_GET(self):
        self.serve(write=self.wfile.write)

    def serve(self, write):
        app = self.app
        path = self.path.split("?", 1)[0]
        if path == "/.json":
            return self.json_status()
        index = self.file_from_path(path)
        if index is None:
            return self.send_error(404, "no such file")
        size = app.size(index)
        try:
            span = parse_range(self.headers.get("Range"), size)
        except Unsatisfiable:
            self.send_response(416)
            self.send_header("Content-Range", "bytes */%d" % size)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return
        if span is None:
            start, end, code = 0, size - 1, 200
        else:
            start, end, code = span[0], span[1], 206
        self.send_response(code)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if code == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        if write is None:
            return
        try:
            app.stream(index, start, end, write)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the player seeked away, or probed the size and hung up
        except Exception as exc:
            # A single request that could not be served -- the player seeked
            # away, or one piece was unreadable -- is not the play failing.
            print(TAG + "warning serving %s: %s" % (path, exc), flush=True)

    def file_from_path(self, path):
        """'/' is the file being played; '/<n>' is file n, for subtitles."""
        app = self.app
        if path in ("", "/"):
            return app.index
        digits = path.strip("/")
        if not digits.isdigit():
            return None
        index = int(digits)
        if 0 <= index < app.files.num_files():
            return index
        return None

    def json_status(self):
        body = json.dumps(self.app.status()).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        self.wfile.write(body)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, app):
        self.app = app
        super().__init__(address, Handler)


# --------------------------------------------------------------------------
# Startup and the run loop.


def prepare(lt, source, buffer_dir):
    """
    The torrent's parameters and where its saved metadata lives.

    For a magnet the info hash is known before anything is added, which is what
    lets a restart find the .torrent and the resume data it wrote last time.
    """
    if source.startswith("magnet:"):
        params = lt.parse_magnet_uri(source)
        info_hash = hash_text(params.info_hashes)
    else:
        with urllib.request.urlopen(torrent_request(source), timeout=30) as response:
            data = response.read()
        params = lt.add_torrent_params()
        params.ti = lt.torrent_info(data)
        info_hash = hash_text(params.ti.info_hashes())
    torrent_path, resume_path = resume_names(buffer_dir, info_hash)
    if params.ti is not None and not os.path.isfile(torrent_path):
        try:
            atomic_write(
                torrent_path,
                lt.bencode(lt.create_torrent(params.ti).generate()),
            )
        except Exception as exc:
            print(TAG + "metadata not saved: %s" % exc, flush=True)
    return params, torrent_path, resume_path


def add_torrent(lt, session, params, buffer_dir, torrent_path, resume_path):
    """
    Add the torrent, reusing what is already on disk when we can.

    Resume data is what makes a second start instant: without it libtorrent
    hashes the whole buffer before it serves anything, which for a 2GB film is
    the 121 seconds the old source spent verifying. It also carries the
    bitfield, so a film that is entirely on the card starts with no swarm.
    """
    if os.path.isfile(torrent_path):
        try:
            params.ti = lt.torrent_info(torrent_path)
        except Exception as exc:
            print(TAG + "saved metadata ignored: %s" % exc, flush=True)
    if os.path.isfile(resume_path) and params.ti is not None:
        try:
            with open(resume_path, "rb") as f:
                resumed = lt.read_resume_data(f.read())
            resumed.ti = params.ti
            params = resumed
        except Exception as exc:
            print(TAG + "resume data ignored: %s" % exc, flush=True)
    params.save_path = buffer_dir
    return session.add_torrent(params)


def waiting_status(handle, started):
    st = handle.status()
    return {
        "state": "metadata",
        "peers": int(st.num_peers),
        "seeds": int(st.num_seeds),
        "speed": int(st.download_rate),
        "uptime": int(time.time() - started),
    }


def print_status(stats):
    print(STATUS_TAG + json.dumps(stats, separators=(",", ":")), flush=True)


def save_resume(app, path, timeout=RESUME_GRACE):
    """
    Ask for resume data and wait, briefly, for it to be produced.

    Never raises. This runs from the status loop, and a film must not stop
    because its bookkeeping could not be written: losing resume data costs a
    re-check on the next start, not the play that is running.
    """
    try:
        app.alerts.resume = None
        app.handle.save_resume_data()
        deadline = time.time() + timeout
        with app.alerts.changed:
            while app.alerts.resume is None and time.time() < deadline:
                app.alerts.changed.wait(0.1)
            data = app.alerts.resume
        if not data:
            return False
        atomic_write(path, data)
        return True
    except Exception as exc:
        print(TAG + "resume data not saved: %s" % exc, flush=True)
        return False


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", help="magnet or http(s) URL of a .torrent")
    parser.add_argument("--dir", required=True, help="where files are kept")
    parser.add_argument("--port", type=int, help="HTTP port; not needed with --list")
    parser.add_argument(
        "--list",
        action="store_true",
        help="print the torrent's files as JSON and exit, downloading nothing",
    )
    parser.add_argument("--index", type=int, default=0, help="file to play")
    parser.add_argument("--subs", default="", help="comma separated file indexes")
    parser.add_argument(
        "--metadata-timeout",
        type=float,
        default=METADATA_TIMEOUT,
        help="seconds to wait for metadata; 0 waits for ever",
    )
    return parser.parse_args(argv)


def recheck(app, stopping):
    """
    Repair a storage error by rechecking the torrent, then re-arm the pieces.

    Used for the opening piece before serving and for the film's own storage
    during a play. force_recheck() is asynchronous: the state can still read
    "downloading" for a moment, and arming the crop against the bitfield that
    is about to be rebuilt is how the phantom piece gets read again. A check
    also resets the crop, so the pieces are armed after it, not before.

    Returns False when the stage is stopping.
    """
    app.alerts.clear_fatal()
    app.handle.force_recheck()
    next_status = time.time() + STATUS_EVERY
    begun = time.time()
    while (
        "checking" not in str(app.handle.status().state)
        and time.time() - begun < 10
    ):
        if stopping["now"]:
            return False
        time.sleep(0.2)
        if time.time() >= next_status:
            next_status = time.time() + STATUS_EVERY
            print_status(app.status())
    while "checking" in str(app.handle.status().state):
        if stopping["now"]:
            return False
        time.sleep(0.5)
        if time.time() >= next_status:
            next_status = time.time() + STATUS_EVERY
            print_status(app.status())
    app.crop()
    app.prime()
    # Alerts raised while the check and the crop were running describe the
    # state that has just been repaired.
    app.alerts.clear_fatal()
    return True


def main(argv=None):
    args = parse_args(argv)
    lt = load_libtorrent()
    os.makedirs(args.dir, exist_ok=True)
    subs = [int(part) for part in args.subs.split(",") if part.strip().isdigit()]

    session = session_for(lt)
    started = time.time()
    params, torrent_path, resume_path = prepare(lt, args.source, args.dir)
    handle = add_torrent(lt, session, params, args.dir, torrent_path, resume_path)

    deadline = (
        started + args.metadata_timeout if args.metadata_timeout > 0 else None
    )
    while not handle.status().has_metadata:
        session.wait_for_alert(500)
        print_status(waiting_status(handle, started))
        if deadline is not None and time.time() > deadline:
            peers = handle.status().num_peers
            print(
                TAG + "error no metadata after %ds with %d peer(s); the torrent "
                "may have no sources" % (args.metadata_timeout, peers),
                flush=True,
            )
            return 3

    if not os.path.isfile(torrent_path):
        try:
            atomic_write(
                torrent_path,
                lt.bencode(lt.create_torrent(handle.torrent_file()).generate()),
            )
        except Exception as exc:
            print(TAG + "metadata not saved: %s" % exc, flush=True)

    if args.list:
        info = handle.torrent_file()
        files = [
            {
                "path": info.files().file_path(i),
                "size": int(info.files().file_size(i)),
            }
            for i in range(info.num_files())
        ]
        print(FILES_TAG + json.dumps(files, separators=(",", ":")), flush=True)
        return 0

    if args.port is None:
        print(TAG + "error --port is required to serve", flush=True)
        return 2

    app = App(lt, session, handle, args.index, subs, args.dir)
    app.metadata_after = time.time() - started
    app.crop()
    server = Server(("127.0.0.1", args.port), app)
    print(TAG + "listening on 127.0.0.1:%d" % args.port, flush=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app.prime()
    print(TAG + "primed", flush=True)
    app.alerts.start()

    stopping = {"now": False}

    def stop(signum, frame):
        stopping["now"] = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    # Do not put the player on the port before there is a byte to read.
    #
    # The wrap-around comment in bt_serve_retry.sh is about a crash after
    # "serving": the process is restarted, binds the same port and serves the
    # same file, but the player was pointed at it in between, gets a refused
    # connection and never comes back. Waiting for the first piece before
    # saying "serving" moves that window before the player is attached: if the
    # native crash comes now, the retry is invisible and the bar simply keeps
    # counting. A poorly seeded file can wait here for as long as it takes.
    first = app.first_piece(app.index)
    last = app.last_piece_of(app.index)
    next_status = time.time()
    if first <= last:
        # The bitfield can claim the opening piece is here when its bytes are
        # gone: a piece is stored whole in the file it starts in, and an
        # earlier session may have written the boundary piece into a part file
        # that was truncated since. Every read of it then fails with ENOENT,
        # which is what "could not open the stream" was. Read the opening piece
        # once before saying "serving"; if it cannot be read, recheck, which
        # turns the phantom piece into a genuinely missing one that downloads
        # like any other.
        for attempt in range(3):
            while not app.handle.have_piece(first):
                if stopping["now"]:
                    app.close()
                    return 0
                if app.alerts.fatal and attempt >= 2:
                    print(TAG + "error " + app.alerts.fatal, flush=True)
                    return 4
                time.sleep(0.2)
                if time.time() >= next_status:
                    next_status = time.time() + STATUS_EVERY
                    print_status(app.status())
            try:
                app.alerts.read_piece(app.handle, first, timeout=15)
                break
            except IOError as exc:
                if not app.alerts.fatal:
                    # Present but slow, not missing: serving will wait on it,
                    # which is the normal wait for a poorly seeded piece.
                    app.alerts.clear_fatal()
                    break
                print(
                    TAG + "opening piece unreadable (%s); rechecking" % exc,
                    flush=True,
                )
            if not recheck(app, stopping):
                app.close()
                return 0
            next_status = time.time()
        else:
            print(
                TAG + "error opening piece still unreadable after recheck",
                flush=True,
            )
            return 4

    index = app.index
    print(
        TAG + "serving http://127.0.0.1:%d/ index=%d name=%s length=%d pieces=%d top=%s"
        % (args.port, index, app.name(index), app.size(index),
           app.info.num_pieces(), app.top_entry(index)),
        flush=True,
    )
    print_status(app.status())
    app.start_prefetch()

    next_status = time.time()
    next_resume = time.time() + RESUME_EVERY
    rechecks = 0
    while not stopping["now"]:
        time.sleep(0.2)
        if app.alerts.pending_expired():
            app.alerts.promote_pending()
        if app.alerts.fatal:
            rechecks += 1
            if rechecks > MAX_FILM_RECHECKS:
                print(TAG + "error " + app.alerts.fatal, flush=True)
                return 4
            print(
                TAG
                + "storage error on the film (%s); rechecking" % app.alerts.fatal,
                flush=True,
            )
            if not recheck(app, stopping):
                app.close()
                return 0
            next_status = time.time()
            continue
        if time.time() >= next_status:
            next_status = time.time() + STATUS_EVERY
            print_status(app.status())
        if time.time() >= next_resume:
            next_resume = time.time() + RESUME_EVERY
            save_resume(app, resume_path)

    app.close()
    saved = save_resume(app, resume_path)
    print(
        TAG + "stopping, resume data %s" % ("saved" if saved else "not saved"),
        flush=True,
    )
    return 0


def run():
    """main(), but a traceback still ends with one line the stage can report."""
    try:
        return main()
    except SystemExit:
        raise
    except BaseException as exc:
        import traceback

        traceback.print_exc()
        print(TAG + "error %s: %s" % (type(exc).__name__, exc), flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(run())
