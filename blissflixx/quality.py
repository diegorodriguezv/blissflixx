"""
The installation-wide ceiling on video quality.

One setting, read by the player's format choice and by the channels that offer
more than one release of the same thing. It is a *preference*, not a filter:
zero means "best available", and any other value is a maximum height. A source
that only has a higher quality still plays -- hiding a film because its only
copy is 1080p is worse than showing it, and the same rule already governs the
player's format fallbacks.

The setting lives in data/settings/system beside the title, because it is about
this installation rather than about one channel.
"""

import sys

from .settings import load, save

#: The settings document this option shares with the title.
SETTINGS_FILE = "system"

#: The key and the value that means "whatever the source has".
KEY = "max_height"
DEFAULT = 0

#: The heights the interface offers. 1080 is the hardware's ceiling; 480 is the
#: step below 720 that a 512 MB board or a slow connection can still use.
ALLOWED = (0, 480, 720, 1080)

#: What a best-available setting asks for. The player cannot present more.
MAX_HEIGHT = 1080

#: A board below this much RAM is the 512 MB class: Pi Zero 2 W, Orange Pi Lite.
#: A 1 GB Pi reports 905-920 MB, so it is not caught by this.
LOW_MEMORY_KB = 640 * 1024

#: What such a board starts at. It is a ceiling the user can change, not a
#: hidden decision about what the box is allowed to play.
LOW_MEMORY_HEIGHT = 720


def stored():
    """The system settings document, or an empty one."""
    data = load(SETTINGS_FILE)
    return data if isinstance(data, dict) else {}


def max_height():
    """
    The configured height, or zero for best available.

    A hand-edited file with nonsense in it is read as the default rather than
    failing a play: the option is a preference, and the player has to work.
    """
    try:
        height = int(stored().get(KEY))
    except (TypeError, ValueError):
        return DEFAULT
    return height if height in ALLOWED else DEFAULT


def checked(value):
    """The height for an interface value. Raises ValueError with the reason."""
    try:
        height = int(value)
    except (TypeError, ValueError):
        raise ValueError("Maximum quality must be a number")
    if height not in ALLOWED:
        raise ValueError(
            "Maximum quality must be 0 (best), or one of %s"
            % ", ".join(str(h) for h in ALLOWED if h)
        )
    return height


def label(height=None):
    """What the interface says: "Best available" or "Up to 720p"."""
    if height is None:
        height = max_height()
    return "Best available" if not height else "Up to %dp" % height


def _mem_total_kb(path):
    """MemTotal from a meminfo file, or None when it cannot be read."""
    try:
        with open(path) as handle:
            for line in handle:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


def apply_low_memory_default(meminfo="/proc/meminfo"):
    """
    Set 720p on a 512 MB-class board, unless a quality has been chosen.

    Called by the installer. It writes only when the setting is absent: zero is
    a choice ("best available") as much as 720 is, and an operator's value is
    never overruled. Returns the sentence for the install log, or None when
    there was nothing to do.
    """
    data = stored()
    if KEY in data:
        return None
    total = _mem_total_kb(meminfo)
    if total is None or total >= LOW_MEMORY_KB:
        return None
    data[KEY] = LOW_MEMORY_HEIGHT
    save(SETTINGS_FILE, data)
    return (
        "  quality: %dp (small board; change it on the System options page)"
        % LOW_MEMORY_HEIGHT
    )


def main(argv=None):
    """The installer's use: `python -m blissflixx.quality default`."""
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["default"]:
        try:
            sentence = apply_low_memory_default()
        except OSError as error:
            print("  quality: could not write it: %s" % error, file=sys.stderr)
            return 1
        if sentence:
            print(sentence)
        return 0
    print("usage: python -m blissflixx.quality default", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
