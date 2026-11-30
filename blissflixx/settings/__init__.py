"""
Installation settings: small JSON documents under ``data/settings``.

The file is the truth. A cache avoids reading the card on every page render, but
it is checked against the file's modification time and size before it is used,
so an edit made by ``configure.sh`` or by hand is seen without a restart. A
missing or unreadable file reads as an empty document, which every caller
already treats as "nothing set".

Writes are atomic. The document is serialised first, written beside the real
file, flushed and renamed over it; a crash mid-write leaves the previous file
intact instead of a truncated one. The directory is created if needed, and the
rename (and the directory entry) are fsynced, because these boxes are powered
off at the wall.

``load`` returns a copy. A caller that mutates what it loaded is working on its
own document; it has to ``save`` for anyone else to see the change.
"""

import copy
import json
import os
import tempfile

from ..paths import SETTINGS_PATH

#: name -> ((mtime_ns, size), document)
_cache = {}


def load(name):
    """The document for name, or an empty dict. A fresh copy, never the cache."""
    fullpath = _get_path(name)
    try:
        stat = os.stat(fullpath)
    except OSError:
        _cache.pop(name, None)
        return {}

    key = (stat.st_mtime_ns, stat.st_size)
    cached = _cache.get(name)
    if cached is not None and cached[0] == key:
        return copy.deepcopy(cached[1])

    try:
        with open(fullpath, "r") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        # Gone between stat and open, or not JSON. Do not cache the failure: a
        # file fixed in place should be read next time.
        return {}
    _cache[name] = (key, data)
    return copy.deepcopy(data)


def save(name, data):
    """Write the document for name, atomically."""
    fullpath = _get_path(name)
    directory = os.path.dirname(fullpath)
    os.makedirs(directory, exist_ok=True)

    # Serialise before touching anything: a value that cannot be encoded must
    # not cost the previous document.
    payload = json.dumps(data)

    descriptor, temp = tempfile.mkstemp(prefix="." + name + ".", dir=directory)
    try:
        with os.fdopen(descriptor, "w") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        # mkstemp is 0600; settings files have always been readable, and an
        # installer writing one as another user must still be readable here.
        os.chmod(temp, 0o644)
        os.replace(temp, fullpath)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise

    # The rename is only durable once the directory entry is on disk.
    try:
        directory_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        # Some filesystems refuse fsync on a directory; the write itself is
        # still atomic.
        pass

    try:
        stat = os.stat(fullpath)
        key = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        key = None
    _cache[name] = (key, copy.deepcopy(data))


def _get_path(name):
    return os.path.join(SETTINGS_PATH, name)
