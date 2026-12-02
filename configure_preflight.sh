#!/usr/bin/env bash

# What this machine is, decided before the installer touches anything.
#
# Sourced by configure.sh, and by the tests: this file defines functions and
# defaults and does nothing on its own. The installer asks one question of it --
# may the install go ahead? -- and prints the answer, so a log from someone
# else's Pi says which board it ran on.
#
# Why before: the install takes about half an hour, and every stage after the
# first one changes the machine. A board that cannot work should be refused in
# the first second, with the reason, rather than after a long install that ends
# at a black screen or a traceback. The README's "Supported hardware" table is
# the same list of reasons, written for a person.
#
# The checks after the gate are advice rather than refusals: a missing KMS
# overlay, a small CMA pool or no CEC adapter are things this script can name
# and the person can fix, but not things it edits. The boot configuration is
# the firmware's, and a script that rewrites it is a script that can strand a
# card -- the same reason the node runtime is kept out of the system paths.
#
# The paths are variables because these checks have to be exercisable
# somewhere other than the hardware they describe: the project has no Pi 4 or
# Pi 5, so their os-release, device-tree and /sys files live in the tests as
# text. PREFLIGHT_ROOT moves all of them for a whole tree.

PREFLIGHT_ROOT=${PREFLIGHT_ROOT:-}
PREFLIGHT_OS_RELEASE=${PREFLIGHT_OS_RELEASE:-$PREFLIGHT_ROOT/etc/os-release}
PREFLIGHT_MODEL=${PREFLIGHT_MODEL:-$PREFLIGHT_ROOT/proc/device-tree/model}
PREFLIGHT_MEMINFO=${PREFLIGHT_MEMINFO:-$PREFLIGHT_ROOT/proc/meminfo}
PREFLIGHT_DRM=${PREFLIGHT_DRM:-$PREFLIGHT_ROOT/sys/class/drm}
PREFLIGHT_BOOT_CONFIG=${PREFLIGHT_BOOT_CONFIG:-$PREFLIGHT_ROOT/boot/firmware/config.txt}
PREFLIGHT_CMDLINE=${PREFLIGHT_CMDLINE:-$PREFLIGHT_ROOT/boot/firmware/cmdline.txt}
PREFLIGHT_CEC=${PREFLIGHT_CEC:-$PREFLIGHT_ROOT/dev}
PREFLIGHT_ASOUND_CARDS=${PREFLIGHT_ASOUND_CARDS:-$PREFLIGHT_ROOT/proc/asound/cards}

#: The interpreter that can read the player's effective configuration. The
#: checkout's environment when it exists; --check works without it and says so.
PREFLIGHT_VENV_PYTHON=${PREFLIGHT_VENV_PYTHON:-./virtualenv/bin/python}

#: The CMA pool the tested Pi 3s run with. Below this, the display can fail to
#: allocate a plane while the disk is empty, which reads as a black screen.
PREFLIGHT_CMA_MIN_KB=262144

preflight_field() {
    # One key from os-release, quotes removed. Returns 1 when the file or the
    # key is absent, which is how the caller tells "trixie" from "no idea" --
    # an empty string would have hidden a missing file behind a missing value.
    local key=$1 line
    [ -r "$PREFLIGHT_OS_RELEASE" ] || return 1
    line=$(grep -m1 "^$key=" "$PREFLIGHT_OS_RELEASE" 2>/dev/null) || return 1
    line=${line#*=}
    line=${line#\"}
    line=${line%\"}
    line=${line#\'}
    line=${line%\'}
    printf '%s\n' "$line"
}

preflight_model() {
    # The firmware's own name for the board, with the trailing NUL removed. A
    # development machine has no device tree, and says so by printing nothing.
    local model=""
    if [ -r "$PREFLIGHT_MODEL" ]; then
        model=$(tr -d '\0' < "$PREFLIGHT_MODEL")
    fi
    printf '%s\n' "$model"
}

preflight_pi5() {
    # Pi 5 has its own overlay name. The 500 and CM5 are the same silicon and
    # the same overlay.
    printf '%s\n' "$1" |
        grep -qiE "Raspberry Pi 5|Raspberry Pi 500|Compute Module 5"
}

preflight_display() {
    # The television output, and what to do when there is none.
    #
    # The player renders through KMS (:0drm_vout), so no DRM connector is not a
    # cosmetic problem: the install finishes and the screen stays blank. The
    # connector exists while the vc4-kms-v3d overlay is loaded whether the TV is
    # on or off, so its absence means the overlay is not there -- not that the
    # TV is asleep.
    #
    # Nothing is edited. config.txt belongs to the firmware, and a script that
    # rewrites it can leave a card that boots to nothing; the exact line is
    # printed instead.
    local model overlay port state status

    model=$(preflight_model)
    [ -n "$model" ] || return 0

    for status in "$PREFLIGHT_DRM"/card*-HDMI-A-*/status
    do
        [ -r "$status" ] || continue
        port=$(basename "$(dirname "$status")")
        state=$(cat "$status")
        echo "  Display: ${port#*-} $state"
        return 0
    done

    if grep -qE "^[[:space:]]*dtoverlay=vc4-kms-v3d(-pi5)?([,[:space:]]|$)" \
        "$PREFLIGHT_BOOT_CONFIG" 2>/dev/null; then
        echo "  Display: no HDMI connector, although vc4-kms-v3d is configured."
        echo "  Check dmesg for vc4 errors; the overlay does not need adding again."
        return 1
    fi

    overlay="dtoverlay=vc4-kms-v3d"
    if preflight_pi5 "$model"; then
        overlay="dtoverlay=vc4-kms-v3d-pi5"
    fi
    echo "  Display: no KMS HDMI connector found; the player needs one."
    echo "  Add this line to $PREFLIGHT_BOOT_CONFIG and reboot:"
    echo ""
    echo "      $overlay"
    return 1
}

preflight_cma() {
    # The display's own memory pool, which is where a black screen usually
    # starts. A play that cannot get a buffer says
    #
    #     Failed to allocate LBM entry: -28
    #     Atomic commit failed: No space left on device
    #
    # which reads like a full disk and is not one. The tested Pi 3s run with
    # 256 MB and 384 MB; below the smaller of those, say so while the person is
    # still at the installer rather than at a blank television.
    local model total

    model=$(preflight_model)
    [ -n "$model" ] || return 0

    total=$(awk '/^CmaTotal:/ {print $2}' "$PREFLIGHT_MEMINFO" 2>/dev/null)
    case "$total" in
        ''|*[!0-9]*) return 0 ;;
    esac
    [ "$total" -lt "$PREFLIGHT_CMA_MIN_KB" ] || return 0

    echo "  CMA: $((total / 1024)) MB; the tested Pi 3s reserve" \
        "$((PREFLIGHT_CMA_MIN_KB / 1024)) MB or more."
    if grep -qE "(^|[[:space:]])cma=" "$PREFLIGHT_CMDLINE" 2>/dev/null; then
        echo "  cma= is already set in $PREFLIGHT_CMDLINE; check the size there."
    else
        echo "  A small pool fails as a black screen, not as a full disk. To raise it,"
        echo "  append cma=256M to the single line in" \
            "$PREFLIGHT_CMDLINE and reboot."
    fi
}

preflight_cec() {
    # Whether the TV remote has hardware to talk to. Informational: the CEC
    # service is installed and enabled on every box, and stays off until
    # data/settings/cec.json turns it on, because the unit has to be running
    # before that file can be honoured. This line is for the person who wonders
    # why the remote does nothing.
    local device model

    model=$(preflight_model)
    [ -n "$model" ] || return 0

    for device in "$PREFLIGHT_CEC"/cec*
    do
        if [ -e "$device" ]; then
            echo "  CEC: $device present"
            return 0
        fi
    done
    echo "  CEC: no /dev/cec device; the TV remote (optional) cannot work here."
}

preflight_gate() {
    # 0: install here. 1: refuse, with the reason on stderr. The reasons are the
    # rows of the README table that say "Not supported", and each one names the
    # thing that is missing rather than only the rule that is broken.
    local arch model pretty codename version_id machine

    arch=$(uname -m)
    model=$(preflight_model)
    pretty=$(preflight_field PRETTY_NAME || true)
    codename=$(preflight_field VERSION_CODENAME || true)
    version_id=$(preflight_field VERSION_ID || true)

    case "$arch" in
        armv7l|aarch64|arm64) ;;
        x86_64|amd64) ;;
        armv6l)
            echo "BlissFlixx requires a Raspberry Pi 3 or later: ARMv6 has no" 1>&2
            echo "Python or Node builds and cannot decode 1080p. The Pi 1, Zero," 1>&2
            echo "Zero W/WH and CM1 are below the supported hardware." 1>&2
            return 1
            ;;
        *)
            echo "BlissFlixx installs on Raspberry Pi OS (armv7l or aarch64) or" 1>&2
            echo "on x86_64 for development. This machine reports $arch." 1>&2
            return 1
            ;;
    esac

    # A Raspberry Pi has to be on Trixie. The wheel names in configure_py.sh,
    # the ALSA and DRM device names the player expects, and package names
    # changed with the release; a Bookworm install gets far enough to fail in
    # ways that look like a player or a download problem rather than an OS one.
    #
    # x86_64 is the development machine, where this is written and tested, and
    # is not held to the Pi image.
    case "$arch" in
        armv7l|aarch64|arm64)
            if [ "$codename" != "trixie" ] && [ "$version_id" != "13" ]; then
                if [ -z "$pretty" ] && [ -z "$codename" ]; then
                    echo "BlissFlixx requires Raspberry Pi OS 13 (trixie), and" 1>&2
                    echo "$PREFLIGHT_OS_RELEASE could not be read." 1>&2
                else
                    echo "BlissFlixx requires Raspberry Pi OS 13 (trixie)." 1>&2
                    echo "This is ${pretty:-an unknown system}." 1>&2
                fi
                echo "Upgrading in place is not supported: write a fresh Trixie" 1>&2
                echo "image. See \"Supported hardware\" in README.md." 1>&2
                return 1
            fi
            ;;
    esac

    if [ -n "$model" ]; then
        machine="$model ($arch)"
    elif [ "$arch" = "x86_64" ] || [ "$arch" = "amd64" ]; then
        machine="$arch development machine"
    else
        machine="$arch (no board model)"
    fi
    echo "  Machine: $machine"
    if [ -n "$pretty" ]; then
        echo "  System:  $pretty"
    fi

    # Said once, here, because "it works on my laptop" and "the picture did not
    # come out" are the same install with different output hardware.
    if [ "$arch" = "x86_64" ] || [ "$arch" = "amd64" ]; then
        echo "  Note: KMS/drm_vout (the television output) is Raspberry Pi"
        echo "  hardware. Only the Pi image is a supported release build."
    fi
    return 0
}

preflight_meminfo_kb() {
    # One number from /proc/meminfo, in kB. Empty when the key is absent, which
    # is how a kernel without CMA is told from a CMA of zero.
    awk -v key="$1:" '$1 == key {print $2; exit}' "$PREFLIGHT_MEMINFO" 2>/dev/null
}

preflight_sound_cards() {
    # The ALSA card ids, in card order, for the report. The player's own
    # reading is hardware.py's; this is only what the machine has, and must not
    # need the Python environment that --check is usually run before.
    awk '
        match($0, /\[[^]]*\]/) {
            id = substr($0, RSTART + 1, RLENGTH - 2)
            gsub(/[[:space:]]+$/, "", id)
            printf "%s%s", sep, id
            sep = ", "
        }
        END { if (sep) print "" }
    ' "$PREFLIGHT_ASOUND_CARDS" 2>/dev/null
}

preflight_player() {
    # The player as it will actually run: the binary, audio device, video
    # output and quality ceiling after the settings are merged over the
    # defaults. That merge lives in the application, so it is asked rather than
    # reimplemented -- and if the environment is not installed yet, the report
    # says that instead of guessing.
    local python=$PREFLIGHT_VENV_PYTHON config version found source
    local -a lines
    local binary audio video module quality_text

    if [ ! -x "$python" ]; then
        echo "  Player:  not installed yet (./configure.sh installs it)"
        return 0
    fi

    config=$("$python" -c '
from blissflixx.player.vlcproc import VlcProcess
from blissflixx.quality import label as quality_label
proc = VlcProcess.from_settings()
print(proc.opt("binary"))
print(proc.opt("audio_device"))
print(proc.opt("video_output"))
print(proc.opt("video_output_module"))
print(quality_label())
' 2>/dev/null)

    if [ -z "$config" ]; then
        echo "  Player:  the configuration could not be read; run ./configure.sh"
        return 0
    fi
    mapfile -t lines <<< "$config"
    binary=${lines[0]:-}
    audio=${lines[1]:-}
    video=${lines[2]:-}
    module=${lines[3]:-}
    quality_text=${lines[4]:-}

    found=""
    if [ -n "$binary" ]; then
        found=$(command -v "$binary" 2>/dev/null || true)
    fi
    if [ -n "$found" ]; then
        version=$("$binary" --version 2>&1 | head -1)
        echo "  Player:  ${version:-$binary}"
    else
        echo "  Player:  ${binary:-cvlc} not found"
    fi

    source="built-in defaults"
    if [ -e data/settings/player-vlc ]; then
        source="data/settings/player-vlc"
    fi
    if [ -n "$audio" ]; then
        echo "  Audio:   $audio ($source)"
    fi
    if [ -n "$video" ]; then
        echo "  Video:   $video via ${module:-?}"
    fi
    if [ -n "$quality_text" ]; then
        echo "  Quality: $quality_text"
    fi
}

preflight_report() {
    # Everything --check prints, and the return value a script can use: 1 when
    # this machine is unsupported or has no display to render on, 0 otherwise.
    # An uninstalled player is reported but is not a failure: --check exists to
    # be run before the install.
    local status=0 memtotal cma_total cma_free cards

    echo "BlissFlixx hardware check"
    preflight_gate || return 1

    memtotal=$(preflight_meminfo_kb MemTotal)
    if [ -n "$memtotal" ]; then
        cma_total=$(preflight_meminfo_kb CmaTotal)
        cma_free=$(preflight_meminfo_kb CmaFree)
        if [ -n "$cma_total" ] && [ "$cma_total" -gt 0 ] 2>/dev/null; then
            echo "  Memory:  $((memtotal / 1024)) MB total, CMA $((cma_total / 1024)) MB ($((cma_free / 1024)) MB free)"
        else
            echo "  Memory:  $((memtotal / 1024)) MB total"
        fi
    fi

    preflight_display || status=1
    preflight_cma

    cards=$(preflight_sound_cards)
    if [ -n "$cards" ]; then
        echo "  Sound:   $cards"
    else
        echo "  Sound:   no ALSA cards"
    fi

    preflight_cec

    echo "  Disk:    $(df -h . 2>/dev/null | awk 'NR==2 {print $4}') free at $(pwd)"
    preflight_player
    return "$status"
}
