#!/usr/bin/env python3

"""
Report whether VLC is installed and runnable.

configure.sh installs packages; this checks that the binary VLC's defaults name
is actually on the box, and prints the extra flags and device names for
reference. It does not open the ALSA or KMS devices: whether a card exists
depends on the board and on what is plugged into it, which is a question for the
person at the television, not for this script.

The check is derived from VLC's defaults, so a changed binary is covered without
editing a list in this file.
"""

import os
import shutil
import sys

from .player.vlcproc import VlcProcess


class Check:
    """One thing that has to be present for the player to run."""

    def __init__(self, label, kind, value):
        self.label = label
        self.kind = kind
        self.value = value

    def __repr__(self):
        return "Check(%r, %r, %r)" % (self.label, self.kind, self.value)

    def to_dict(self):
        return {"label": self.label, "kind": self.kind, "value": self.value}


class Result:
    def __init__(self, check, ok, detail=""):
        self.check = check
        self.ok = ok
        self.detail = detail

    def to_dict(self):
        return dict(self.check.to_dict(), ok=self.ok, detail=self.detail)


def plan_checks(config=None):
    """
    What has to be present for the player to run.

    Derived from the defaults merged with the settings, so a box that moved the
    binary is checked where it actually is.
    """
    if config is None:
        config = VlcProcess.from_settings().config
    checks = [Check("binary", "executable", config["binary"])]

    if "extra_args" in config:
        # Nothing to check, but noting the flags would help someone reading a
        # failure. Recorded as informational rather than verified.
        checks.append(Check("flags", "informational", " ".join(config["extra_args"])))

    return checks


def run_check(check):
    if check.kind == "executable":
        found = (
            shutil.which(check.value)
            if os.sep not in check.value
            else (check.value if os.path.exists(check.value) else None)
        )
        return Result(check, found is not None, found or "not on PATH")

    if check.kind == "informational":
        return Result(check, True, check.value)

    return Result(check, False, "unknown check kind " + check.kind)


def run_all():
    return [run_check(check) for check in plan_checks()]


def render(results):
    """The checks, one per line, under the player's name."""
    lines = ["", "VLC"]
    for r in results:
        if r.check.kind == "informational":
            lines.append("    flags        " + r.detail)
            continue
        lines.append(
            "    [%s] %-14s %s%s"
            % (
                "ok" if r.ok else "MISSING",
                r.check.value,
                r.check.label,
                "" if r.ok else "  <- " + r.detail,
            )
        )
    return "\n".join(lines)


def is_ready(results):
    """Whether every real check passed. No checks at all is not a pass."""
    relevant = [r for r in results if r.check.kind != "informational"]
    return bool(relevant) and all(r.ok for r in relevant)


def missing(results):
    return [
        r.check.value for r in results if not r.ok and r.check.kind != "informational"
    ]


def main(argv=None):
    results = run_all()

    print("Player readiness")
    print(render(results))
    print("")

    if not is_ready(results):
        print("VLC is NOT ready:")
        print("  " + ", ".join(missing(results)))
        print("")
        print("To fix:  apt install vlc")
        return 1

    print("VLC is ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
