"""
What the machine actually has, as opposed to what it is configured with.

The player's audio device names an ALSA card. That name can be written on one
machine and read on another, and it can be written while the television is off:
the card exists then, but which port the screen is on cannot be seen. Two
questions come up on both sides of an install -- which sound cards are here, and
which HDMI connector has a screen on it -- and the installer and the player have
to answer them the same way, so the answers live here.

The one thing written from here is `data/settings/player-vlc`: the installer
records the detected card on the machine it saw, and only when the operator has
not already written one. That write lives beside the detection so the file
format and the answer that fills it are in one place, and because running it as
the user who owns the checkout gives the file the right owner without a chown.
"""

import glob
import os
import re
import sys

from . import settings

#: One card per entry, with continuation lines for the description:
#:
#:      0 [vc4hdmi        ]: vc4-hdmi - vc4-hdmi
#:                           vc4-hdmi
CARDS_PATH = "/proc/asound/cards"

#: card<N>-HDMI-A-<port>/status says "connected" while a screen is on the port.
DRM_PATH = "/sys/class/drm"

_CARD_LINE = re.compile(r"^\s*(\d+)\s+\[(.+?)\]\s*:\s*(.*)$")
_CARD_OPTION = re.compile(r"CARD=([^,]+)")
_HDMI_CONNECTOR = re.compile(r"-HDMI-A-(\d+)$")

#: The ALSA driver the Pi's HDMI outputs use. Matched against the card's
#: description rather than its id, because the id has names like vc4hdmi and
#: vc4hdmi0 depending on the kernel, while the driver has stayed vc4-hdmi.
HDMI_DRIVER = "vc4-hdmi"


def sound_cards(path=CARDS_PATH):
    """
    [(card id, description)] for every ALSA card, in card order.

    An empty list means no ALSA cards, or no /proc/asound to ask. Callers treat
    both the same: nothing here can be named.
    """
    cards = []
    try:
        with open(path) as handle:
            lines = handle.readlines()
    except OSError:
        return cards

    for line in lines:
        match = _CARD_LINE.match(line)
        if match:
            cards.append((match.group(2).strip(), match.group(3).strip()))
    return cards


def hdmi_connectors(root=DRM_PATH):
    """
    [(port number, state)] for each HDMI connector the display driver exposes.

    The port number is the one in HDMI-A-<n>: port 1 is the first HDMI output,
    port 2 the second. State is the kernel's word -- "connected" is what
    matters; a TV that is off says disconnected.
    """
    connectors = []
    pattern = os.path.join(root, "card*-HDMI-A-*", "status")
    for status in glob.glob(pattern):
        name = os.path.basename(os.path.dirname(status))
        match = _HDMI_CONNECTOR.search(name)
        if match is None:
            continue
        try:
            with open(status) as handle:
                state = handle.read().strip()
        except OSError:
            continue
        connectors.append((int(match.group(1)), state))
    return sorted(connectors)


def resolve_audio_device(device, cards=None):
    """
    The configured device, with a card name this machine does not have replaced.

    Only the card name changes: the output (hdmi:, plughw:), the DEV number and
    any other option are the operator's, and are left exactly as they were. The
    replacement is the first HDMI card the Pi driver exposes, because the
    alternative to a wrong name is no sound at all.

    On a machine with no vc4-hdmi card nothing is known better, and the device
    is returned unchanged -- a desktop's PCH or pulse name must survive.
    """
    if cards is None:
        cards = sound_cards()

    match = _CARD_OPTION.search(device)
    if match is None:
        return device
    if match.group(1) in [card_id for card_id, _ in cards]:
        return device

    replacement = next(
        (card_id for card_id, description in cards if HDMI_DRIVER in description),
        None,
    )
    if replacement is None:
        return device
    return device[: match.start(1)] + replacement + device[match.end(1) :]


def detect_audio_device(cards=None, connectors=None):
    """
    The ALSA device for the television, or None when it cannot be told.

    A connected HDMI connector names the port, and the port names the card:
    HDMI-A-1 is the first output, which the driver calls vc4hdmi0; HDMI-A-2 is
    vc4hdmi1. A Pi 3 has one output and one HDMI card, whose id it gives as
    vc4hdmi with no number, so a single HDMI card is accepted whatever the
    connector says.

    None means "do not write a guess": with two ports and nothing connected,
    both answers are equally likely to be the wrong one, and the player's own
    fallback at play time (when the TV is on) is the better place to decide.
    """
    if cards is None:
        cards = sound_cards()
    if connectors is None:
        connectors = hdmi_connectors()

    ids = [card_id for card_id, _ in cards]
    hdmi = [card_id for card_id, description in cards if HDMI_DRIVER in description]

    for port, state in connectors:
        if state != "connected":
            continue
        card_id = "vc4hdmi%d" % (port - 1)
        if card_id in ids:
            return "hdmi:CARD=%s,DEV=0" % card_id

    if len(hdmi) == 1:
        return "hdmi:CARD=%s,DEV=0" % hdmi[0]
    return None


def apply_audio_default():
    """
    Record the television's sound card in data/settings/player-vlc.

    Only when the file is absent: an operator who wrote one -- even one this
    module would not have chosen -- has said what they want, and an upgrade
    must not overrule them. The player's fallback still fixes a card that is
    not on the machine at play time.

    Returns the sentence the installer prints.
    """
    path = os.path.join(settings.SETTINGS_PATH, "player-vlc")
    if os.path.exists(path):
        return "  audio device: data/settings/player-vlc already sets it"

    device = detect_audio_device()
    if device is None:
        return (
            "  audio device: no connected HDMI connector; "
            "the player will use its default"
        )

    settings.save("player-vlc", {"audio_device": device})
    return "  audio device: " + device


def main(argv=None):
    """
    The installer's two uses: ask for the device, or record it.

    `audio-default` says what it did in a line the install log keeps, which is
    also how a person reading the log later knows which card was detected. A
    failure is a real one -- the write did not happen -- and exits 1.
    """
    argv = sys.argv[1:] if argv is None else argv

    if argv == ["audio-device"]:
        device = detect_audio_device()
        if device is None:
            return 1
        print(device)
        return 0

    if argv == ["audio-default"]:
        try:
            print(apply_audio_default())
        except OSError as error:
            print("  audio device: could not write it: %s" % error, file=sys.stderr)
            return 1
        return 0

    print(
        "usage: python -m blissflixx.hardware audio-device|audio-default",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
