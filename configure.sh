#!/usr/bin/env bash

# Install system dependencies for blissflixx.

# How long each part took, and how long the whole thing did.
#
# Printed as it goes rather than only at the end, because this script runs for
# the best part of an hour and the interesting failure is not the one that
# stops it: an apt repository that fails partway leaves a machine that looks
# installed and is not, and the only way to tell is which stage is missing
# from the log. Stage timings make that visible without a timestamp on every
# file.
SECONDS=0
# Empty, not 0. SECONDS is also 0 when the script starts, so a zero sentinel
# collided with it: the first stage set STAGE_START to 0, the "has a stage
# started" test kept reading 0 as "no", and that stage was never reported at
# all. Running a single stage printed nothing and looked like the work had been
# skipped. Tested with -n rather than arithmetic, because a string is what says
# "unset" without having to pick a number nothing legitimate can be.
STAGE_START=0

stage() {
    # Called at the end of a stage, with its name. The second field is the time
    # since the previous stage ended, which is this stage's own duration.
    #
    # It used to print the *previous* name with this stage's time, so every line
    # named one stage and timed another: a fresh install reported "peerflix
    # removed 13m43s" for what was actually the Python environment downloading,
    # which sends anyone reading it after the wrong thing.
    local now=$SECONDS
    printf '  %-28s %s\n' "$1" "$(elapsed $((now - STAGE_START)))"
    STAGE_START=$now
}

# Seconds as 1h02m03s or 45s, whichever is readable.
elapsed() {
    local s=$1
    if [ $s -ge 3600 ]; then
        printf '%dh%02dm%02ds' $((s / 3600)) $(((s % 3600) / 60)) $((s % 60))
    elif [ $s -ge 60 ]; then
        printf '%dm%02ds' $((s / 60)) $((s % 60))
    else
        printf '%ds' "$s"
    fi
}

usage() {
    cat <<'EOF'
Usage: sudo ./configure.sh [options]

Installs BlissFlixx's dependencies, Python environment and services.

  --no-boot      install the dependencies but not the boot service
  -boot          install the boot service (the default; kept for old scripts)
  -only          do only the options named, and nothing else
  -blank         configure screen blanking
  -rejoin        install rejoin.service (Wi-Fi repair)
  -no-players    skip the player packages
  --check        print what this machine is and what it can do; changes nothing
  -uninstall     remove the services and system files BlissFlixx installed
  -h, --help     show this help and exit
EOF
}

# Options are matched exactly. The old tests were substrings of the whole
# argument list, so -boot was found inside --no-boot and --no-boot installed
# the service it was named to skip. Anything not listed is refused rather than
# silently ignored: a typo used to do nothing and look like success.
ONLY=0
NO_BOOT=0
BOOT=0
BLANK=0
REJOIN=0
UNINSTALL=0
NO_PLAYERS=0
CHECK=0

for arg in "$@"
do
    case "$arg" in
        -only) ONLY=1 ;;
        --no-boot) NO_BOOT=1 ;;
        -boot) BOOT=1 ;;
        -blank) BLANK=1 ;;
        -rejoin) REJOIN=1 ;;
        -uninstall) UNINSTALL=1 ;;
        -no-players) NO_PLAYERS=1 ;;
        -check|--check) CHECK=1 ;;
        -h|--help) usage; exit 0 ;;
        *)
            echo "Unknown option: $arg" 1>&2
            echo "" 1>&2
            usage 1>&2
            exit 2
            ;;
    esac
done

if [ "$NO_BOOT" = 1 ] && [ "$BOOT" = 1 ]; then
    echo "Use either -boot or --no-boot, not both." 1>&2
    exit 2
fi

# --check answers a question and exits. Mixing it with an install option would
# silently ignore that option, which is the failure mode this script's option
# parsing exists to avoid.
if [ "$CHECK" = 1 ] &&
   { [ "$UNINSTALL" = 1 ] || [ "$BLANK" = 1 ] || [ "$REJOIN" = 1 ] ||
     [ "$BOOT" = 1 ] || [ "$NO_BOOT" = 1 ] || [ "$ONLY" = 1 ] ||
     [ "$NO_PLAYERS" = 1 ]; }; then
    echo "Use --check on its own." 1>&2
    exit 2
fi

# -uninstall is removal, not something to combine with an install option: it
# exits before the install blocks, so the other option would be silently
# ignored.
if [ "$UNINSTALL" = 1 ] &&
   { [ "$BLANK" = 1 ] || [ "$REJOIN" = 1 ] || [ "$BOOT" = 1 ] ||
     [ "$NO_BOOT" = 1 ] || [ "$ONLY" = 1 ] || [ "$NO_PLAYERS" = 1 ]; }; then
    echo "Use -uninstall on its own." 1>&2
    exit 2
fi

# Where this script is, and the checks it shares with -check. Before the root
# test: --check is a report, and reading /proc does not need to change the
# machine.
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
. "$SCRIPT_DIR/configure_preflight.sh"

if [ "$CHECK" = 1 ]; then
    preflight_report
    exit $?
fi

# Make sure only root can run our script
if [ "$(id -u)" != "0" ]; then
    echo "This script must be run using sudo" 1>&1
    exit 1
fi

# What this machine is, before anything is installed.
#
# Skipped for -uninstall: removal has to work on a machine that is no longer
# supported, or never was, and the question does not apply to taking this
# project's own files off it.
if [ "$UNINSTALL" = 0 ]; then
    preflight_gate || exit 1
    # Advice, not gates: each prints only when something needs a person, and
    # none of them edits the boot configuration.
    preflight_display
    preflight_cma
    preflight_cec
fi

# Where the boot cmdline is, when there is one. Used by -blank to add
# consoleblank= and by -uninstall to report that it is still there.
bf_cmdline_file() {
    if [ -f /boot/firmware/cmdline.txt ]; then
        echo /boot/firmware/cmdline.txt
    elif [ -f /boot/cmdline.txt ]; then
        echo /boot/cmdline.txt
    else
        return 1
    fi
}

# -uninstall is its own job: removing what was installed, not installing it
# again and then removing it. This used to sit at the end of the script, after
# the full install block, so the command that advertises removal spent half an
# hour installing first.
if [ "$UNINSTALL" = 1 ]; then
    . "$SCRIPT_DIR/configure_uninstall.sh" || exit 1
    bf_uninstall "$(bf_cmdline_file || true)" || exit 1
    exit 0
fi

# The person this is being installed for.
#
# logname asks the terminal, and there is not always one: run through
# systemd-run or any other detached shell it prints nothing, and an empty name
# was written into the unit as "User=" -- which means root -- while
# "sudo -u ./configure_py.sh" failed with "unknown user". SUDO_USER is
# whatever sudo was told to become, which is exactly the person who typed the
# password, and it does not need a terminal.
BF_USER="${SUDO_USER:-$(logname 2>/dev/null || whoami)}"

# apt, with the patience this needs.
#
# The Raspberry Pi archive and its mirrors drop connections often enough --
# especially at peak hours -- that one attempt is not a plan. apt is told to
# retry each download and to give up on a stalled one after 30 seconds, and the
# whole command is attempted a few times with a pause between. Re-running the
# script by hand was the old answer to a bad mirror; this is that, without the
# person.
APT_OPTS=(
    -o Acquire::Retries=5
    -o Acquire::http::Timeout=30
    -o Acquire::https::Timeout=30
)
apt_run() {
    local attempt
    for attempt in 1 2 3 4
    do
        if apt-get "${APT_OPTS[@]}" "$@"; then
            return 0
        fi
        if [ "$attempt" -lt 4 ]; then
            echo "  apt failed (attempt $attempt of 4), retrying in 10s"
            sleep 10
        fi
    done
    return 1
}

# A package set that must be present. A partial mirror makes apt exit without
# everything it was asked for, and a box that "looks installed" is the worst
# outcome: say which ones are missing and stop, with the command that finishes
# the job on the next run.
install_or_stop() {
    if apt_run install -y --no-install-recommends "$@"; then
        return 0
    fi
    echo ""
    echo "These packages did not install:"
    echo "    $*"
    echo ""
    echo "The archive was probably having a bad moment. Run this again -- it"
    echo "picks up where it left off:"
    echo ""
    echo "    sudo ./configure.sh"
    echo ""
    exit 1
}

require_packages() {
    local missing="" pkg
    for pkg in "$@"
    do
        dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null |
            grep -q "install ok installed" || missing="$missing $pkg"
    done
    if [ -n "$missing" ]; then
        echo ""
        echo "These packages are not installed:"
        echo "   $missing"
        echo ""
        echo "Run this again -- it picks up where it left off:"
        echo ""
        echo "    sudo ./configure.sh"
        echo ""
        exit 1
    fi
}

if [ "$ONLY" = 1 ]; then
    echo running only optional arguments
else
    echo ""
    echo "============================================================"
    echo ""
    echo "Installing system dependencies... (This will take a while)"
    echo "Expect about 25 minutes on a Raspberry Pi 3."
    echo ""
    echo "============================================================"

    echo "  Updating package lists"
    if ! apt_run update; then
        echo "  package lists could not be refreshed; carrying on with the ones"
        echo "  already here. If the install fails below, run it again."
    fi
    stage "package lists"

    # A JavaScript runtime, for yt-dlp's YouTube extraction.
    #
    # Not the distribution's. yt-dlp refuses node below version 22 and Raspberry
    # Pi OS ships 20. This is the pinned LTS release, unpacked into the checkout
    # instead of installed system-wide: swapping the system node would move the
    # runtime the distribution's own packages were installed with, which is a
    # change to the machine rather than to this project. blissflixx/player/nodejs.py is
    # the one place that knows the path.
    #
    # Checked against the release's own SHASUMS256.txt. A download that arrives
    # damaged is a mystery later ("it worked on the other Pi"), and a runtime
    # that moved on its own is the sort of change everything else here is pinned
    # against.
    NODE_VERSION="v22.23.3"
    case "$(uname -m)" in
        armv7l) NODE_ARCH="linux-armv7l" ;;
        aarch64|arm64) NODE_ARCH="linux-arm64" ;;
        x86_64|amd64) NODE_ARCH="linux-x64" ;;
        *) NODE_ARCH="" ;;
    esac
    NODE_TARBALL="node-$NODE_VERSION-$NODE_ARCH.tar.xz"
    if [ -x data/node/bin/node ] &&
       [ "$(data/node/bin/node --version 2>/dev/null)" = "$NODE_VERSION" ]; then
        # Already unpacked by an earlier run. Re-running the installer to finish
        # something else must not download 26MB again on a slow connection.
        echo "  node $NODE_VERSION already in $(pwd)/data/node"
    elif [ -n "$NODE_ARCH" ] &&
       curl -fsS --retry 5 --retry-delay 5 --retry-all-errors -C - \
           --connect-timeout 20 --max-time 300 -o "/tmp/$NODE_TARBALL" \
           "https://nodejs.org/dist/$NODE_VERSION/$NODE_TARBALL" &&
       curl -fsS --retry 5 --retry-delay 5 --retry-all-errors \
           --connect-timeout 20 --max-time 120 -o /tmp/SHASUMS256.txt \
           "https://nodejs.org/dist/$NODE_VERSION/SHASUMS256.txt" &&
       ( cd /tmp && grep " $NODE_TARBALL\$" SHASUMS256.txt | sha256sum -c - ); then
        mkdir -p data/node
        # Only the runtime is used: yt-dlp runs `node` for YouTube's JavaScript
        # challenges. The tarball also carries 65MB of C++ headers for building
        # native addons and 18MB of npm and corepack, none of which anything here
        # runs, so only the binary is extracted -- 103MB written instead of 187MB.
        tar -xJf "/tmp/$NODE_TARBALL" -C data/node --strip-components=1 \
            "node-$NODE_VERSION-$NODE_ARCH/bin/node" \
            "node-$NODE_VERSION-$NODE_ARCH/LICENSE"
        echo "  node $NODE_VERSION in $(pwd)/data/node ($(du -sh data/node | cut -f1))"
    else
        echo "  node $NODE_VERSION not installed; yt-dlp will fall back to quickjs"
    fi
    rm -f "/tmp/$NODE_TARBALL" /tmp/SHASUMS256.txt
    stage "node runtime"

    # The player. VLC's metapackage exists to give you a desktop application:
    # it depends on vlc-plugin-qt and qt6-wayland, and recommends 43MB of UI
    # translations, skins, samba, visualisation and notification plugins. The
    # application runs cvlc with no window and no menus, so what it needs is the
    # cli binary, the base plugins (demuxers, decoders, the DRM output and ALSA)
    # and the video output plugins. Measured on a Pi 3: 31MB instead of 80MB,
    # same picture, same hardware decoder.
    if [ "$NO_PLAYERS" = 0 ]; then
        install_or_stop vlc-bin vlc-plugin-base vlc-plugin-video-output
        stage "vlc"
    fi

    # Everything else in one transaction: the fallback JavaScript runtime, the
    # fonts subtitles are drawn with, git for updates, the virtual environment,
    # libtorrent, and ffmpeg for the yt-dlp paths that remux.
    #
    # --no-install-recommends keeps the optional halves of these packages off a
    # box that will never use them. It is safe for each of these: git runs
    # without its recommends, and the rest are leaves.
    #
    # python3-venv pulls python3-pip with it, and the system pip is not used --
    # only the venv's -- so pip is not named.
    #
    # libxml2-dev and libxslt1-dev are deliberately absent: they are only needed
    # to *build* lxml, and lxml ships a manylinux wheel for armv7l and aarch64.
    # configure_py.sh asks for that wheel explicitly, so a version without one
    # fails at install instead of compiling against missing headers.
    install_or_stop \
        quickjs fonts-freefont-ttf git python3-venv python3-libtorrent ffmpeg v4l-utils
    stage "tools"

    # What a play actually needs. Checked rather than assumed: a mirror that
    # dropped a package leaves apt reporting success, and the failure would
    # otherwise surface much later as a missing player or a torrent stage that
    # cannot start.
    require_packages vlc-bin vlc-plugin-base vlc-plugin-video-output \
        python3-libtorrent quickjs fonts-freefont-ttf ffmpeg git python3-venv
    stage "packages verified"

    # Boxes upgraded from older versions carry packages this one does not use:
    # the two retired players, and the distribution's yt-dlp (which arrived as
    # mpv's recommended dependency, and whose virtualenv replacement is unpinned
    # deliberately). Purged only when present, so a fresh install does not pay
    # for the check twice.
    if dpkg-query -W -f='${Status}' mpv 2>/dev/null | grep -q "install ok installed"
    then
        apt_run purge -y mpv gstreamer1.0-tools gstreamer1.0-plugins-base \
            gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
            gstreamer1.0-libav > /dev/null 2>&1 || true
    fi
    if dpkg-query -W -f='${Status}' yt-dlp 2>/dev/null | grep -q "install ok installed"
    then
        apt_run purge -y yt-dlp > /dev/null 2>&1 || true
    fi
    stage "upgrades cleaned"
    
    # Binding port 80 needs no help here: the service unit asks for
    # CAP_NET_BIND_SERVICE itself, through AmbientCapabilities, which scopes the
    # capability to the service rather than to the interpreter.
    #
    # This used to be a file capability set on python3, which is granted to
    # every Python program on the machine and survives uninstall. It was also
    # unreliable -- on a current Raspberry Pi OS the xattr was not visible on
    # any binary that was running, so nothing could say what was actually
    # allowing the bind.

    # Torrents are fetched by libtorrent, in the system python
    # (python3-libtorrent, installed above), so there is no node torrent engine
    # to install, patch or keep up to date. A box upgraded from a version that
    # had one still carries it -- 43MB of npm tree and its launcher -- so it is
    # removed here rather than left to rot.
    rm -rf /usr/local/lib/node_modules/peerflix
    rm -f /usr/local/bin/peerflix
    stage "peerflix removed"
    
    # Configure python dependencies as the person the install is for: they own
    # the checkout, and a virtualenv built by root is not theirs to run.
    #
    # Fatal on failure. A pip download that timed out used to leave a venv with
    # no yt-dlp and no lxml, and the script carried on to install a service that
    # could not start: the install looked finished and was not. A new card
    # deserves to be told, with the command that finishes the job.
    if ! sudo -u "$BF_USER" ./configure_py.sh; then
        echo ""
        echo "Python dependencies did not install."
        echo "Fix the connection and run this again -- it picks up where it left off:"
        echo ""
        echo "    sudo ./configure.sh"
        echo ""
        echo "or only the python part:"
        echo ""
        echo "    sudo -u $BF_USER ./configure_py.sh"
        echo ""
        exit 1
    fi
    stage "python virtual environment"

    # The television's sound card, written down on the machine it was seen on.
    #
    # The player has a default card name that is right on a Pi 3 (vc4hdmi) and
    # wrong on a Pi 4 or 5, where the ports are vc4hdmi0 and vc4hdmi1: the
    # picture plays and the sound is missing, with nothing in the log naming a
    # card. The card is detected here, while the television is usually on,
    # rather than assumed at play time.
    #
    # Written only when the file is absent, and as the person the install is
    # for, so an operator's own file is never overruled and this one is theirs
    # to edit. No connected connector is not a failure: the player falls back
    # to the card that is present when it starts.
    sudo -u "$BF_USER" ./virtualenv/bin/python -m blissflixx.hardware audio-default ||
        echo "  audio device: not recorded; the player will detect it"

    # On a 512 MB-class board, start at 720p: the decode buffers, the network
    # and the CPU all shrink, and the picture still fits the television. Only
    # when no quality has been chosen -- zero ("best available") is a choice
    # too, and an operator's value is never overruled. The System options page
    # changes it later.
    sudo -u "$BF_USER" ./virtualenv/bin/python -m blissflixx.quality default ||
        echo "  quality: not recorded; the default stays best available"
    stage "player defaults"

    # Report what is actually usable. The binary is checked against VLC's
    # defaults; the ALSA and video output names are printed for
    # reference, because whether a card exists depends on the board and what
    # is plugged into it.
    echo ""
    echo "============================================================"
    echo ""
    sudo -u "$BF_USER" ./virtualenv/bin/blissflixx-doctor || true
    echo ""
    echo "============================================================"
    echo ""
    stage "checking what is usable"
    echo "Dependencies installed in $(elapsed $SECONDS)."
    echo ""

    # Phoenix has no `lib` alias, no old-style plugin loader and no shim
    # scripts. A box upgraded from an older version still carries the pieces
    # that made them work; nothing reads them now, and leaving them makes it
    # look as though editing them would matter. The plugin checkouts in
    # plugins/ are the user's and are not touched. Removed at the end, after
    # the virtualenv and the services have been written, so a failure earlier
    # leaves an upgraded box working rather than half cleaned.
    rm -rf "$SCRIPT_DIR/lib/yt-dlp" "$SCRIPT_DIR/oldplugins"
    rm -f "$SCRIPT_DIR/bin/cec_listener.py"
    if [ -f "$SCRIPT_DIR/lib/__init__.py" ]; then
        rm -f "$SCRIPT_DIR/lib/__init__.py"
    fi
    rmdir "$SCRIPT_DIR/lib" "$SCRIPT_DIR/bin" 2>/dev/null || true
    stage "compatibility leftovers removed"
fi

# The boot service. Installed by default: this is a television application, and
# an install that does not start when the box does is not finished. --no-boot is
# for a checkout somebody starts by hand.
#
# -boot is still accepted, since it used to be required, and now asks for what
# already happens.

# -only keeps its old meaning -- do nothing except what was named -- so there
# the service has to be asked for with -boot. Every other run installs it.
if [ "$NO_BOOT" = 0 ] &&
   { [ "$ONLY" = 0 ] || [ "$BOOT" = 1 ]; } ; then
    # A fresh card has no such unit; that is not a failure worth printing.
    systemctl stop blissflixx.service 2>/dev/null || true
    systemctl disable blissflixx.service 2>/dev/null || true
  cat << _contents > /etc/systemd/system/blissflixx.service
[Unit]
Description=Blissflixx service
After=network-online.target

[Service]
Type=simple
Restart=always
User=${BF_USER}
WorkingDirectory=$(pwd)
ExecStart='$(pwd)/run.sh'

# To bind port 80 without root. Scoped to this service rather than granted to
# the interpreter: a file capability on python3 belongs to every Python program
# on the machine, not just this one, and outlives the install that put it there.
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE

[Install]
WantedBy=default.target
_contents
    # systemd execs this directly; a checkout without the bit fails with
    # status 126 and a service that will not start.
    chmod +x run.sh
    # The checks above run the application as root, which can leave data/ owned
    # by root; the service then cannot create its own directories and fails at
    # startup with a PermissionError on data/playlists.
    chown -R "$BF_USER":"$BF_USER" "$(pwd)"
    systemctl daemon-reload
    systemctl enable blissflixx.service
    # Started, not just enabled. The unit was stopped at the top of this block,
    # and enabling only says "start it next time the machine boots" -- so
    # running this took the server down and left it there, and the interface
    # answered "It looks like the server is not running" to everything until the
    # next reboot. Found by installing the reboot button and then pressing it:
    # the click reached a server that this script had already taken away.
    systemctl restart blissflixx.service
    stage "the startup service"

    # The TV remote over HDMI-CEC. Installed for every box and off until
    # data/settings/cec.json enables it; the process exits at once while it is
    # off, so an install without the remote is not running anything extra.
    cat << _cec_contents > /etc/systemd/system/blissflixx-cec.service
[Unit]
Description=Blissflixx TV remote (HDMI-CEC)
After=blissflixx.service

[Service]
Type=simple
Restart=on-failure
User=${BF_USER}
WorkingDirectory=$(pwd)
ExecStart=$(pwd)/virtualenv/bin/blissflixx-cec

[Install]
WantedBy=default.target
_cec_contents
    systemctl daemon-reload
    systemctl enable blissflixx-cec.service
    systemctl restart blissflixx-cec.service
    stage "the TV remote service"

    # Who ran this. SUDO_USER is what sudo sets it to, and it is the only one
    # of these that is right when configure.sh is run over ssh with no
    # terminal, which is how it usually is. A wrong name here means a grant
    # nobody matches, and a check below that passes for the wrong person.
    # Defined before both uses, which are far apart in this block.
    BF_USER="${SUDO_USER:-$(logname 2>/dev/null || whoami)}"

    # The interface has a REBOOT button, and it could not work.
    #
    # Not because of permissions, which is where this went looking first. The
    # server runs from this service, and a service has no login session, so its
    # loginuid is unset:
    #
    #     $ cat /proc/self/loginuid
    #     4294967295
    #
    # which is -1. libaudit needs a loginuid to record which user invoked a
    # command, finds none, cannot open the audit log, and sudo gives up before
    # it has read anything at all:
    #
    #     sudo: error initializing audit plugin sudoers_audit
    #
    # `sudo -l`, which only reads the policy and asks no question, fails
    # identically. So no sudo grant can fix it, however carefully written --
    # sudo never reaches the point of reading one. The same command over ssh,
    # where loginuid is 1000, works every time, which is what makes this look
    # like a permissions problem from a terminal and not one from a service.
    #
    # polkit is the mechanism built for this. It authorises a named action for a
    # subject, and "inactive" is its word for a process with no session, which
    # is exactly what this service is. So the rule below allows the two power
    # actions, and nothing else.
    #
    # Numbered 99 so it sorts after the distribution's own rules, which is the
    # order polkit applies them in.
  cat << _contents > /etc/polkit-1/rules.d/99-blissflixx-power.rules
// Written by configure.sh. The reboot and shutdown buttons.
//
// This is JavaScript, not XML. polkit compiles its rules as scripts, and on
// Debian bookworm that dialect is JavaScript -- the distribution's own rules
// are polkit.addRule(function(action, subject) {...}). An XML rule goes to the
// same compiler and is refused:
//
//     Error compiling script .../99-blissflixx-power.rules:
//         SyntaxError: parse error (line 1)
//
// "SyntaxError" and "parse error" are the JavaScript compiler talking, and the
// line is whichever line the JavaScript first went wrong on -- here line 1,
// which held <policyconfig>. Written as XML twice before that message was read
// as what it was: a syntax error in a script, not a malformed document. The
// XML looked perfectly valid, and it was.
//
// Narrow on purpose: two actions, and only for the account BlissFlixx runs as.
// The rule applies whether or not there is a session, and the sessionless case
// is the one that matters -- the server is a service and has none.
polkit.addRule(function(action, subject) {
    if (action.id == "org.freedesktop.login1.reboot" ||
        action.id == "org.freedesktop.login1.reboot-multiple" ||
        action.id == "org.freedesktop.login1.power-off" ||
        action.id == "org.freedesktop.login1.power-off-multiple") {
        if (subject.user == "$BF_USER") {
            return polkit.Result.YES;
        }
    }
});
_contents
    chmod 644 /etc/polkit-1/rules.d/99-blissflixx-power.rules

    # Reloaded and then checked, so a rule that does not take effect is
    # reported by the install that wrote it rather than discovered later by
    # pressing the button.
    #
    # With --process naming a process the account owns, because pkcheck with no
    # subject at all does not say "not authorised" -- it says "Subject not
    # specified" and exits 126, which is a question that was never asked. An
    # earlier version of this check ran it that way and reported a warning on an
    # install that worked, which is worse than no check: it teaches you to
    # distrust the one thing that is telling you the truth.
    #
    # Checked twice. The second runs it under setsid, so the process has no
    # session -- which is the BlissFlixx server, and the only case this rule
    # exists for. polkit reports no error when a rule compiles but does not
    # cover a sessionless subject, it just refuses, so without that second
    # check the install would pass and the button would still fail.
    systemctl reload polkit
    BF_ACTION=org.freedesktop.login1.reboot
    if ! sudo -u "$BF_USER" sh -c "pkcheck --action-id $BF_ACTION --process \$\$" > /dev/null 2>&1 ; then
        echo "  WARNING: the reboot rule is not taking effect for $BF_USER." 1>&2
        echo "  polkit's own log says why:" 1>&2
        journalctl -u polkit --since "1 min ago" --no-pager 2>/dev/null | \
            grep -i "99-blissflixx" | tail -2 | sed 's/^/    /' 1>&2
    elif ! sudo -u "$BF_USER" setsid sh -c "pkcheck --action-id $BF_ACTION --process \$\$" > /dev/null 2>&1 ; then
        echo "  WARNING: the rule works from a terminal but NOT for a process" 1>&2
        echo "  with no session, which is the BlissFlixx server, so the button" 1>&2
        echo "  will still fail. polkit reports no error for this; it just" 1>&2
        echo "  refuses." 1>&2
    fi

    # The restart helper stays a sudo grant, because it runs from a terminal
    # where sudo works and is not involved in the above. It is what a manual
    # restart after an update goes through, and nothing created it on a clean
    # install -- the grant named a file that was not there.
  cat << _contents > /usr/local/sbin/blissflixx-restart
#!/bin/sh
# Restart BlissFlixx. Unit is hardcoded; arguments ignored.
exec /usr/bin/systemctl restart blissflixx.service
_contents
    chmod 755 /usr/local/sbin/blissflixx-restart

    # Removed, not left: an earlier attempt at the reboot and shutdown buttons
    # went through sudo, with a grant and a script per action. Neither can work
    # -- sudo cannot run from the service that would use them -- and both files
    # are dead on disk afterwards. Nothing on a clean install creates them, so
    # an install that leaves them behind has quietly diverged from one.
    rm -f /usr/local/sbin/blissflixx-reboot /usr/local/sbin/blissflixx-halt

    # Who ran this, for the sudo grant below. Set at the top of this block.
    cat << _contents > /etc/sudoers.d/blissflixx
# Written by configure.sh. The script takes no arguments, which is why the empty
# pair of quotes at the end: that is how a sudoers command with no arguments is
# spelled, and passing an argument -- even an empty one -- makes sudo ask for a
# password again.
#
# Reboot and halt are deliberately absent. They are a polkit rule instead, in
# 99-blissflixx-power.rules: sudo cannot run from the service that would use
# them, whatever this file says.
$BF_USER ALL=(root) NOPASSWD: /usr/local/sbin/blissflixx-restart ""
_contents
    chmod 440 /etc/sudoers.d/blissflixx

    # Checked before going any further, and removed if it is wrong: a sudoers
    # file that does not parse stops sudo working for everyone on the machine,
    # and the symptom of that is not finding out now. By its full path, since a
    # non-interactive shell may not have /usr/sbin on its PATH -- and the check
    # must not be the thing that skips itself when it cannot find visudo.
    if [ -x /usr/sbin/visudo ] ; then
        if ! /usr/sbin/visudo -cf /etc/sudoers.d/blissflixx > /dev/null 2>&1 ; then
            rm -f /etc/sudoers.d/blissflixx
            echo "The sudo grant did not parse, so it was removed." 1>&2
        fi
    fi
    stage "the reboot and shutdown buttons"
fi

# Kernel console blanking for lite/console installs (cmdline: consoleblank=<secs>).
# Kept separate from service removal: -uninstall removes BlissFlixx-owned files
# but does not modify boot cmdline (it reports consoleblank= instead).
bf_set_consoleblank() {
    local secs="${1:-5}" file
    file="$(bf_cmdline_file)" || {
        echo "No boot cmdline.txt found; skipping kernel consoleblank." 1>&2
        return 1
    }
    python3 - "$file" "$secs" <<'PY'
import sys
path, secs = sys.argv[1], sys.argv[2]
try:
    with open(path, 'r', encoding='utf-8') as f:
        line = f.read().strip()
except Exception as e:
    print(f"Could not read {path}: {e}", file=sys.stderr)
    raise SystemExit(1)
parts = [p for p in line.split() if p and not p.startswith('consoleblank=')]
parts.append('consoleblank=' + secs)
out = ' '.join(parts) + '\n'
try:
    with open(path, 'w', encoding='utf-8') as f:
        f.write(out)
except Exception as e:
    print(f"Could not write {path}: {e}", file=sys.stderr)
    raise SystemExit(1)
print(f"Set consoleblank={secs} in {path} (reboot required)")
PY
}

if [ "$BLANK" = 1 ]; then
    # Lite/console: robust framebuffer/tty blanking via kernel cmdline.
    # (Does not guarantee TV low-power sleep; requires reboot.)
    if ! bf_set_consoleblank 5; then
        echo "Warning: kernel consoleblank was not configured." 1>&2
    fi

    # X/desktop (best-effort): enable DPMS when an X session is available.
    # tvservice-based blanking is no longer used on current Raspberry Pi OS.
    systemctl stop blankscreen.service 2>/dev/null || true
    systemctl disable blankscreen.service 2>/dev/null || true
    cat << _contents > /etc/systemd/system/blankscreen.service
[Unit]
Description=Blank screen (DPMS best-effort) after boot

[Service]
Type=simple
User=${BF_USER}
ExecStart=$(pwd)/blank_screen.sh
ExecStartPre=/bin/sleep 15

[Install]
WantedBy=default.target
_contents
    systemctl daemon-reload
    systemctl enable blankscreen.service
    stage "the blank screen service"
fi

if [ "$REJOIN" = 1 ]; then
    # Absent on a first install; the errors are not a failure.
    systemctl stop rejoin.service 2>/dev/null || true
    systemctl disable rejoin.service 2>/dev/null || true
  cat << _contents > /etc/systemd/system/rejoin.service
[Unit]
Description=Rejoin, a wifi connection repair service
After=network-online.target

[Service]
Type=simple
Restart=always
User=${BF_USER}
WorkingDirectory=$(pwd)
ExecStart='$(pwd)/rejoin.sh'

[Install]
WantedBy=default.target
_contents
    systemctl daemon-reload
    systemctl --now enable rejoin.service
    stage "the wifi repair service"
fi
