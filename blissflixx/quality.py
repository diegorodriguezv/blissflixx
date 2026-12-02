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

from .settings import load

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
