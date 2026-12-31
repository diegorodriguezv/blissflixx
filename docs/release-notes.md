# Phoenix release notes

Phoenix is the current BlissFlixx: the same interface, the same click-to-play
and the same `/api/playr` URLs, on Raspberry Pi OS 13 (Trixie), with VLC as the
only player.

Released on the `phoenix` branch, 2 December 2026. The tag is the release; this
document describes what is in it.

## What is new

### Installing

- **Raspberry Pi OS 13 (Trixie) is required.** The installer refuses Bookworm,
  ARMv6 and unknown machines before it changes anything, and says which rule
  stopped it.
- **`./configure.sh --check`** prints what the machine is and what it can do:
  board, OS, architecture, RAM and CMA, the HDMI/KMS connector, sound cards,
  CEC, free disk, VLC and the effective player configuration. It needs no
  `sudo`, changes nothing, and is the first thing to run on a new card or when
  the picture does not appear.
- **Device defaults are detected.** The HDMI sound card is written to
  `data/settings/player-vlc` on the machine it was seen on, only when the file
  is absent; a card that later disappears is replaced at play time.
- **Advice instead of silent edits.** A missing KMS overlay, a small CMA pool
  or no CEC adapter is named with the exact line to add, but the boot
  configuration is never rewritten.
- **`-uninstall` removes everything the installer wrote** — units, the polkit
  rule, the sudo grant, the helpers — without installing first, and without
  touching `data/` or the packages. It reports a `consoleblank=` it finds.
- **Maximum video quality** (System options): Best available, 1080p, 720p or
  480p. It is used where the source offers a choice — the YouTube/yt-dlp
  format, YTS releases, iptv-org mirrors — and never hides a title that only
  exists above it. A 512 MB-class board starts at 720p.

### Playing

- **VLC is the player.** The old backends and their packages are gone; the
  installer removes leftovers from earlier versions.
- **In-torrent subtitles** are named by language, attached once, and shown as
  separate tracks. A film inside a collection is searched by its own name
  (`1941 - Dumbo.avi` → Dumbo, 1941) instead of the collection's.
- **Pasting a YouTube URL works again.** The page moved its metadata past the
  512KB the Play URL box read; the head is now read up to `</head>`, missing
  details are omitted instead of failing the paste, and a shell page with no
  title takes its name and thumbnail from oEmbed or the video id.
- **A paused torrent keeps fetching.** After a minute without a read, the
  rest of the film is downloaded in the background; resuming serves the
  current window first. A film left paused for days no longer has to find the
  swarm again.
- **A broken subtitle file no longer kills the film.** A storage error on a
  subtitle (the Odyssey case: pieces marked present under a missing `Subs/`
  directory) is a warning for that request; only the film's own storage error
  triggers a recheck.
- **720p is a real option.** Measured on rpitv, a 720p ceiling left 162 MB of
  CMA free against 109 MB at 1080p, and 693 MB available against 624 MB.

### Channels and downloads

- Built-in channels are packages under `blissflixx/channels`. Third-party
  channels are installed distributions found through the
  `blissflixx.channels` entry point; a clone in `plugins/` is not loaded until
  it is installed. Nothing installs plugins automatically: each plugin's README
  has the clone, install and restart steps.
- Channel settings — default feed, blocked words, subtitles and language — are
  per installation, never in the repository.
- **YTS has the website's language menu** in its channel settings: English
  (the default), Foreign, All, and the common named languages. The API has no
  language filter, so the channel reads several pages and keeps that
  language's films; a less common language gives a shorter list.
- YouTube starts in about 17 seconds on the reference Pi 3 after the yt-dlp
  update (91 seconds before).
- Rotten Tomatoes playback works again through a bundled yt-dlp extractor.
- Reboot and shutdown take effect at once. A CEC listener that did not answer
  SIGTERM held every shutdown for 90 seconds; it now stops with the machine.
- IPTV mirrors are ordered by quality and by what this box has seen working.

### Under the hood

- A flat Python package with console entry points, an editable install, and an
  installer that rebuilds it; the updater reinstalls after a pull.
- Settings are written atomically and re-read when they change on disk.
- The test suite is 1851 tests, run green on armhf, arm64 and x86.

## Requirements and breaking changes

- **Raspberry Pi OS 13 (Trixie)**, desktop or lite, 32-bit or 64-bit.
- **Python 3.11 or newer** (Trixie ships 3.13); the installer builds the
  virtualenv.
- **ARMv6 is not supported**: Pi 1, Zero, Zero W/WH and CM1 have no Python or
  Node builds and cannot decode 1080p.
- **Bookworm is not supported.** Upgrading the OS in place is not supported;
  write a fresh Trixie image and copy `data/`.
- The old players (mpv, omxplayer, GStreamer) are gone. A box upgraded from an
  older version has those packages purged by the installer.
- `data/settings`, `data/playlists` and `data/downloads` keep their formats.
  New keys are added only when absent; an operator's file is never overruled.
- **No compatibility alias.** `lib/`, the root `blissflixx.py`,
  `bin/cec_listener.py`, the legacy plugin loader and the old player module
  shim are gone. Plugins must import `blissflixx.chanutils` /
  `blissflixx.playitem`; a clone must be installed
  (`pip install --no-deps -e plugins/<name>`) before the channel manager lists
  it.

## Upgrading

### From an existing BlissFlixx install

1. Back up `data/` (settings, playlists, downloads) — the installer does not
   touch it, but a copy is cheap.
2. Move the checkout to the release:
   ```
   cd ~/blissflixx
   git fetch origin
   git checkout phoenix
   ```
   A checkout with local changes needs them committed or stashed first.
3. Run the installer again:
   ```
   sudo ./configure.sh
   ```
   It installs the Trixie packages, rebuilds the virtualenv, rewrites the
   services, and removes the retired packages and the peerflix leftovers.
4. Check the result:
   ```
   ./configure.sh --check
   ```
5. Open the interface. Settings and playlists are the ones that were there.

A fresh clone works too: clone with `-b phoenix`, copy the old `data/` into the
new checkout, then run `sudo ./configure.sh`.

What survives: `data/settings` (channels, subtitles, `player-vlc`, `cec.json`,
system title and quality), `data/playlists`, `data/downloads`, and third-party
plugin checkouts in `plugins/`. What is rebuilt: the virtualenv, the node
runtime, and the service units. Plugin checkouts are **not loaded until they are
installed** — reinstall each one from its README
(`pip install --no-deps -e plugins/<name>`). The installer removes the pieces
Phoenix no longer reads: the old `lib/` alias and `lib/yt-dlp` checkout,
`oldplugins/`, and the `bin/cec_listener.py` shim.

### From Bookworm

There is no in-place upgrade. Write a Raspberry Pi OS 13 image, clone or copy
the checkout, copy `data/` across, and run `sudo ./configure.sh`. The settings
and playlists are the same files.

### Going back

Check out the previous commit and run the installer again; `data/` is untouched.
On a box that was moved from Bookworm to Trixie, the reliable rollback is the
old image plus its backup of `data/`.

## Supported hardware

| Board | Status | Notes |
|---|---|---|
| Pi 3B / 3B+ / 3A+ / CM3 | **Supported — reference** | Both 32-bit and 64-bit images tested |
| Pi 4B / Pi 400 / CM4 | **Supported** | H.264 hardware decode; HDMI audio `vc4hdmi0` / `vc4hdmi1`. Not yet verified by the project |
| Pi 5 / Pi 500 / CM5 | **Supported with caveats** | No H.264 hardware decoder (software decode; HEVC is hardware); HDMI audio `vc4hdmi0` / `vc4hdmi1`; CEC may need the right port. Not yet verified by the project |
| Zero 2 W | **Runs, but marginal** | Pi 3-class SoC, 512 MB: 32-bit Lite image, expect 720p. Not yet verified by the project |
| Pi 2B | **Not supported** | Installs, but is below the Pi 3 minimum |
| Pi 1 / Zero / Zero W / WH / CM1 | **Not supported** | ARMv6: no Python or Node builds, 1080p impossible |
| Bookworm / legacy images | **Not supported** | Requires Trixie 13 |

## Known limits

These are limits, not bugs waiting for a fix:

- Subtitle delay uses VLC's hotkey through the cli interface; there is no
  first-class verb for it.
- The on-screen overlay is one line at one position.
- Reddit channels read an archive; narrowed flair and search feeds are slower
  and some are refused by the archive.
- CEC is optional and does nothing on a television that does not send CEC
  frames. A Pi 4/5 may need the right HDMI port.
- HDMI "no signal" after stop was reported once and not reproduced; the
  connector and fbcon stayed healthy in the retest.
- The desktop/X blank-screen path is best-effort and still to be validated on a
  fresh desktop image.
- Zero-seed torrents stall, as they should; a partially downloaded film plays
  what is on the card.
- The buffer lives on the SD card and is pruned by least recent use when space
  is needed; the film being played is never a candidate.
- Low-RAM torrent tuning is deferred until a 512 MB board is measured; the
  720p ceiling is the mitigation.
- x86 is for development only.
- The fresh-image matrix (Pi 3, 32-bit and 64-bit, lite and desktop) and the
  release tag are still outstanding. Pi 4, Pi 5 and Zero 2 W remain unverified
  as hardware; the desktop blank-screen path is best-effort until one of those
  fresh desktop runs.

## Verification

At this release: 1851 tests passed on armhf, arm64 and x86 (one live-network
test deselected); install, `--check`, `-uninstall`/restore, `-blank`,
`-rejoin`, the five interface paths (play, playlists, subtitles, View Files,
IMDb), a live torrent, and the memory budget were exercised on the reference
Pi 3s. The measurements and the longer rationale live in
[`docs/phoenix.md`](phoenix.md).
