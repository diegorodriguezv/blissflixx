#!/usr/bin/env bash

# Taking the installer's system files back off a machine.
#
# -uninstall used to remove three service units and stop there. The CEC unit,
# the polkit rule for the power buttons, the sudo grant and the restart helper
# stayed behind on a machine that no longer had an application to use them, so
# "uninstalled" meant "half uninstalled" and nothing on disk said which half.
#
# Sourced by configure.sh; defines functions and does nothing on its own. The
# directories and the systemctl command are variables because this is the one
# part of the installer that deletes files under /etc, and a test must be able
# to point it at a scratch tree instead.
#
# What is *not* removed: the checkout (data, virtualenv, the node runtime) and
# the apt packages. The first is the person's; the second is what apt is for.

BF_UNIT_DIR=${BF_UNIT_DIR:-/etc/systemd/system}
BF_POLKIT_DIR=${BF_POLKIT_DIR:-/etc/polkit-1/rules.d}
BF_SUDOERS_DIR=${BF_SUDOERS_DIR:-/etc/sudoers.d}
BF_SBIN_DIR=${BF_SBIN_DIR:-/usr/local/sbin}

#: The command that talks to systemd. `true` in the tests: stopping units on
#: the machine running the test suite is not a thing a test may do.
BF_SYSTEMCTL=${BF_SYSTEMCTL:-systemctl}

bf_remove_unit() {
    # Stopped before it is disabled, then removed. Every step tolerates the
    # unit being absent: uninstall runs on boxes that never installed the
    # optional ones (-blank, -rejoin), and absence is the normal case there.
    local unit=$1
    "$BF_SYSTEMCTL" stop "$unit" 2>/dev/null || true
    "$BF_SYSTEMCTL" disable "$unit" 2>/dev/null || true
    rm -f "$BF_UNIT_DIR/$unit"
}

bf_report_consoleblank() {
    # -blank appends consoleblank= to the boot cmdline, which is the one thing
    # the installer writes outside /etc. It is reported rather than removed:
    # the cmdline belongs to the firmware, and an uninstall that rewrites it is
    # the silent boot-config edit this installer avoids everywhere else.
    local file=$1
    [ -n "$file" ] || return 0
    grep -qE "(^|[[:space:]])consoleblank=" "$file" 2>/dev/null || return 0
    echo ""
    echo "consoleblank= is still set in $file; ./configure.sh -blank put it"
    echo "there. The boot cmdline is not rewritten here. To undo it, remove"
    echo "that word from the single line in $file and reboot."
}

bf_uninstall() {
    # $1: the boot cmdline.txt, when one was found. Read only, to report.
    # Returns 1 if a file that should have gone is still there: an uninstall
    # that prints a success line over a failed rm teaches the wrong lesson.
    local cmdline=${1:-} failed=0

    bf_remove_unit blissflixx.service || failed=1
    bf_remove_unit blissflixx-cec.service || failed=1
    bf_remove_unit blankscreen.service || failed=1
    bf_remove_unit rejoin.service || failed=1
    "$BF_SYSTEMCTL" daemon-reload 2>/dev/null || true

    rm -f "$BF_POLKIT_DIR/99-blissflixx-power.rules" || failed=1
    # polkit keeps compiled rules in memory; without the reload the reboot and
    # shutdown actions stay allowed until the next boot.
    "$BF_SYSTEMCTL" reload polkit 2>/dev/null || true

    rm -f "$BF_SUDOERS_DIR/blissflixx" || failed=1

    # The helper the restart action calls, and the two files an abandoned
    # attempt at the power buttons left behind on older installs. None of them
    # is on every box; -f treats absence as what it is.
    rm -f "$BF_SBIN_DIR/blissflixx-restart" \
          "$BF_SBIN_DIR/blissflixx-reboot" \
          "$BF_SBIN_DIR/blissflixx-halt" || failed=1

    bf_report_consoleblank "$cmdline"

    if [ "$failed" = 1 ]; then
        echo "Some system files could not be removed; see the errors above." 1>&2
        return 1
    fi

    echo ""
    echo "BlissFlixx's system files are removed. The checkout (data, playlists,"
    echo "settings, the virtualenv) and the installed packages are untouched."
}
