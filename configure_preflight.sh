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
# The two paths are variables because these checks have to be exercisable
# somewhere other than the hardware they describe: the project has no Pi 4 or
# Pi 5, so their os-release and device-tree files live in the tests as text.

PREFLIGHT_OS_RELEASE=${PREFLIGHT_OS_RELEASE:-/etc/os-release}
PREFLIGHT_MODEL=${PREFLIGHT_MODEL:-/proc/device-tree/model}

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
