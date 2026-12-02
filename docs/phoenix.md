# Phoenix

This is the Phoenix release: the code as it stands, what counts as done, and
what is deliberately left out.

Phoenix is not a redesign. It is the old BlissFlixx, made solid: the same jobs,
on current Raspberry Pi OS, with nothing on screen that the person watching
cannot make sense of.

The measure of success is the one from the beginning. Installing BlissFlixx
should be easy enough for someone who has never used it: one command, and a
television. That was real once, and it stopped being true when omxplayer was
retired and the things built around it began to rot one at a time. Phoenix is
about making it work like it did.

That is why the documentation is part of this and not an afterthought. An
install that works for someone who already knows the project is not the same
thing as one that works for someone who has just found it.

The user-facing summary — what changed, requirements, known limits and how to
upgrade — is in [release-notes.md](release-notes.md).

## What counts as done

1. **Every control action is visible.** Pressing something says what happened,
   on the picture, in words. A button that does nothing is indistinguishable
   from a button that was not pressed.
2. **Nothing is asked of the player that it cannot keep answering.** See
   "the interface goes quiet" below; this has cost more time than anything
   else in the VLC work.
3. **Nothing is deleted that the person did not ask to have deleted.** Not on
   stop and not on restart. The torrent buffer is the one exception, and it is
   the person asking for a film that triggers it: when space is needed, the
   least recently used entries are pruned to make room, and the entry being
   played is never a candidate.
4. **A film fits on the disk.** It did not on tmpfs, and could not.
5. **Readable on a television from a sofa**, which is where it is watched.

## Memory budget

What a play costs, measured on the two reference Pi 3s on 2026-12-01. Two
sources: YouTube through yt-dlp's default format (H.264, up to 1080p), and a
torrent of Big Buck Bunny (263 MB, 1080p H.264). Sampled at idle, 30 seconds
into the play, and 8 seconds after stop. One sample per box and source; the
numbers move with the source's resolution and with the network.

**rpi64 — 905 MB, arm64, television off (headless)**

| | idle | 30 s in | after stop |
|---|---:|---:|---:|
| MemAvailable | 690 | 565 | 689 |
| Cached | 584 | 180 | 182 |
| CmaFree | 24 | 86 | 172 |
| `blissflixx` RSS | 79 | 81 | 81 |
| `vlc` RSS | — | 64 | — |
| swap in use | 24 | 23 | 23 |

**rpitv — 920 MB, armhf, television on**

| | idle | 30 s in | after stop |
|---|---:|---:|---:|
| MemAvailable | 742 | 624 | 743 |
| Cached | 352 | 351 | 351 |
| CmaFree | 197 | 109 | 193 |
| `blissflixx` RSS | 34 | 34 | 34 |
| `vlc` RSS | — | 62 | — |
| swap in use | 0 | 0 | 0 |

All figures are MB, rounded; `MemAvailable` is the number to watch, because
`MemFree` is mostly reclaimable page cache. `CmaFree` is the display's own pool
(the television gets its picture from there on a Pi), not system RAM.

What the numbers say:

- **A 1080p play is about 65 MB of VLC**, plus about 90 MB taken from CMA while
  the decoder is running. rpitv returned to its idle CMA after stop; rpi64
  ended with far more free CMA than it started with (172 MB against 24 MB),
  because the play's cache drop emptied a pool that idle page cache had filled.
- **The server is 34 MB** on a freshly restarted box; rpi64 showed 79–81 MB
  after nine days of uptime. CEC is another 16 MB. These are the numbers that
  matter for a small board: VLC plus server plus CEC is roughly 115 MB of
  userland, before page cache and the desktop.
- **rpi64 idle had 584 MB of page cache and only 24 MB of CMA free.** The play
  drops buffer and file cache before it starts (Cached 584 → 180), which is what
  returns CMA to 86 MB. After stop it recovers to 172 MB. The cache drop is not
  housekeeping; on this box it is the difference between a picture and
  `Failed to allocate LBM entry`.
- **A torrent play adds the torrent stage**: a second system-Python process
  running libtorrent. Measured on the same 1080p source (Big Buck Bunny, 263 MB):

  | | rpitv (armhf) | rpi64 (arm64) |
  |---|---:|---:|
  | `vlc` RSS | 53 | 54 |
  | `bt_serve` RSS | 35 | 74 |
  | `blissflixx` RSS | 37 | 90 |
  | `blissflixx-cec` RSS | 17 | 11 |
  | MemAvailable drop | 134 | 143 |
  | CmaFree, idle → playing | 203 → 113 | 178 → 91 |
  | swap in use | 0 | 32 |

  The 64-bit `bt_serve` is about twice the 32-bit one. rpi64's server also
  reads larger (90 against 37 MB), but that box has been up nine days, so
  whether that is 64-bit pointers or accumulation is not settled. The Zero 2
  W's Lite image is 32-bit, so the armhf column is the relevant one: about
  **142 MB of processes** for a torrent play, against about
  115 MB for YouTube. The 16 MB libtorrent cache is inside `bt_serve`; the
  rest is Python, piece buffers and metadata.
- **A 720p ceiling buys headroom where the decoder spends it.** The same
  YouTube play with the quality setting at 720p left `CmaFree` at 162 MB
  (1080p: 109 MB) and `MemAvailable` at 693 MB (624 MB); VLC's RSS was 60 MB
  against 62 MB. The process barely shrinks -- the display pool and the
  headroom do, which is what a small board needs.
- **A 512 MB board** therefore has roughly 140 MB of processes for a torrent
  play plus page cache, and a desktop on the same board would take another
  150–200 MB. It is not a place for 1080p plus XFCE; 720p on a console is the
  realistic shape. There is no 512 MB Pi in the test set; the only 512 MB-class
  machine measured is the Orange Pi Lite (485 MB), and it is not a supported
  target.

The tuning constants behind this are already bounded: `WINDOW = 8` pieces of
read-ahead, `LOW_AHEAD = 4`, a 16 MB libtorrent cache, and 8 seconds of VLC
network cache. Shrinking the window on a small board is not obviously a win; it
is request policy, while the allocation and the decode buffers are what the
table shows. This is why the plan leaves automatic low-RAM tuning deferred
until a 512 MB board is available to measure against.

On a 512 MB-class board the installer does one thing about it: when no quality
has been chosen, it sets **Maximum video quality** to 720p in
`data/settings/system`. It is a ceiling, not a filter -- the YouTube/yt-dlp
format, the YTS torrent choice and the iptv-org mirror order all respect it,
and a film that only exists above it still plays. The System options page
changes it.

## Known limits, agreed

- **Subtitle delay goes through a hotkey.** VLC's cli interface has no verb for
  it, so it is done with the "key" command that simulates the delay hotkey. It
  works, but it is the interface's side effect rather than a first-class one.
- **The overlay is one line at one position.** A marquee reads one line from
  one file, so two stacked messages need two overlays, and that has not been
  shown to work.
- **Reddit posts come from an archive, and the narrowed feeds are the weak
  part.** Six channels read their posts from Arctic Shift rather than from
  Reddit, which no longer answers. A plain subreddit listing answers in about
  two seconds and has not failed. Queries that narrow the listing -- the
  thirty-odd flair feeds in the documentaries channel, the word-search feeds in
  the shortfilms channel, and the search box -- are much weaker: they take
  around seven seconds when they work, and roughly a third of them are refused
  outright with a `422` in about a second and a quarter.

  That is a property of the archive, not a bug that can be fixed here, so the
  work is in not letting it reach the person watching. Three things:

  - A failed read is never cached. It used to be, as an empty list for five
    minutes, which is how one feed sat there silently showing nothing.
  - The whole read is bounded. Retries are a flat second apart rather than
    backing off, and the ceiling is fifteen seconds rather than thirty. The
    worst case measured went from 31.8 seconds to 10.5.
  - A refused archive is reported as what it is. The channel answers `503` and
    the interface shows a sentence saying the archive is busy, rather than an
    empty list that looks like a channel with nothing in it.

  A channel with a `top` feed is also an approximation: the archive cannot rank
  by score, so it reads as the highest scoring posts within a date window
  instead. See the module docstring in `blissflixx/chanutils/reddit`.

  One thing that was ours, and is fixed: flair filters were only being read in
  the quoted form. Written as `flair:Action` and not `flair:"Action"`, every
  one of the twenty-two movie feeds was being served unfiltered, and every feed
  in the channel showed the same thirty posts.

## Channels

Every channel on the test instance was swept: every feed and every search, each
one loaded and read, watching for empty lists, `500`s and stalls. That is the
part of Phoenix that cannot be automated away, because a channel is not broken
or working -- it answers with a list and you have to decide whether that list
is the thing it claims to be.

Most of what was wrong was quietly wrong rather than loudly wrong, which is why
it survived so long. A feed that silently ignored its own filter and showed
the same thirty posts every time looked like a working feed. So did a channel
whose selector no longer matched anything, returning an empty page that parsed
cleanly.

One channel and three smaller entries could not be repaired, and were taken out
rather than left in place:

| Removed | Why |
|---|---|
| **Vimeo** (whole channel) | vimeo.com answers a Raspberry Pi with a Cloudflare challenge page. The page returns `200`, so it reads as success. yt-dlp finds no player config, falls back to a client that needs a login, and every item fails. Its own API is reachable but no longer carries media URLs. Playable only with a Vimeo account. |
| **IPTV.org "NSFW"** | The whole world list holds exactly one such stream, and it did not play. A menu entry listing a single dead stream is worse than not offering it. |
| **TechCrunch "TCTV News"** | The page is a `404`. Search results for the term answer `200` and ignore the query, which is a way of failing that looks like success. |
| **EZTV search** | The API takes an IMDb id and nothing else. There is no title search to map a query onto. |

Two needed more than a selector. **TechCrunch** items are article pages, and
yt-dlp has no extractor for techcrunch.com, so every video in the channel
failed with `Unsupported URL`. The page names the JW Player playlist the video
is served from, and that playlist plays -- so the article URL is exchanged for
the playlist before yt-dlp ever sees it.

**Rotten Tomatoes**, **BBC iPlayer**, **EZTV** and **TechCrunch** had selectors
that no longer matched anything, and were re-read against markup that has since
moved. Rotten Tomatoes parses the structured item list the browse pages
publish, BBC iPlayer matches the current grid and falls back to the carousel
layout that replaced it, EZTV reads the site's own torrent API rather than
scraping a page, and TechCrunch matches the current card and falls back to the
one it replaced.

## Carried into Phoenix

Status of the work raised after the first Phoenix plan. **Done** means on the
release branch with its tests and documentation. In the order they were raised.

### Let the television sleep

`configure.sh -blank` now configures screen blanking in two parts:

- **Lite/console:** sets `consoleblank=5` in the boot kernel cmdline
  (`/boot/firmware/cmdline.txt` or `/boot/cmdline.txt`, idempotent). This blanks
  the framebuffer/tty after inactivity (robust, reboot required) but does not
  guarantee the TV enters low-power/standby; behavior varies by TV.
- **X/desktop:** installs/updates `blankscreen.service` to run `blank_screen.sh`,
  which best-effort enables DPMS via `xset` when an X display is available.
  `tvservice` is no longer used. This path is **not yet runtime-validated** and
  should be tested on a fresh official Raspberry Pi OS desktop/X image.

`-uninstall` removes the BlissFlixx blank-screen service but does not modify boot
cmdline settings.

**Status:** partly done. `consoleblank=5` covers lite/console installs and the
DPMS service is installed for X, but the X path is not validated yet and true TV
sleep remains open. `vcgencmd display_power` was tested on a Pi 3 under KMS and
had no effect; framebuffer blanking affects the console picture, not the TV's
backlight.

**History / still open:** `tvservice -p` (legacy display stack, no longer shipped)
used to produce a blank/sleep-friendly state on some TVs. A true TV-sleep
replacement remains TV-dependent: candidates like `vcgencmd display_power 0/1`,
DRM DPMS, or CEC standby may work on some sets but can cause “no signal” loops
or wake issues on others. If/when active blanking is added, it must be driven by
**player state (not a clock)** so buffering/starting streams are never blanked,
and it must reliably unblank on playback start.

### Say what is happening while a stream loads

**Status: done.** The bar shows the item's title while it loads, and the source
detail line says what the torrent is doing: share on disk, speed, peers, and how
long nothing has arrived. The original note follows.

A torrent can take the better part of a minute to start producing, and all
of that time the screen says `LOADING STREAM`. Long enough that it reads as
frozen rather than as waiting.

What it should say instead is open: what stage it has reached — connecting,
finding peers, downloading, opening — and, where the numbers are known, how
far along it is. The stages are already logged by the torrent source and the download
stage already knows its size, so this is a matter of surfacing what exists
rather than measuring anything new.

The difficulty is the same one as everywhere else in the VLC work: this
wants to report progress over time, and continuous questioning is what stops
the interface answering. It has to be built so that a report is never worth
a stalled seek.

### Volume in finer steps

**Status:** the step is configurable — `volume_step` in
`data/settings/player-vlc` — and is a real percentage; the default remains 10%.

Ten percent per press is what the television wants. Ten presses to silence is
a lot of pressing, and the difference between 40% and 45% matters more at the
bottom of the range than it does at the top. Not before Phoenix.

Note that the ten percent is now a real ten percent. It used to be a fixed step
in VLC's own units, which are 256 to the nominal 100%, so a step that was
labelled 10% was really 10.16% -- and the overlay drifted as it counted down,
showing 100, 89, 79, 69 rather than round numbers.

### Popular videos, from YouTube or an aggregator

**Status: resolved** by narrowing the channel to `/r/youtubevideos`; the
sitewide Reddit listing could not be kept.

There was a YouTube channel (`bfch_youtube`) built on Reddit's sitewide
`/domain/youtube.com` listing: whatever anyone posted anywhere on Reddit that
linked to YouTube. It was retired rather than repaired, and has since come back
as something narrower.

The sitewide listing is what could not be kept. The archive the Reddit channels
now read searches within a named subreddit, and "anywhere on Reddit" is the one
question it cannot be asked -- see "Reddit posts come from an archive, and the
narrowed feeds are the weak part" above. Substituting a subreddit would return
a different thing that looked the same: posts from some subreddit about YouTube,
not posts from everywhere about YouTube.

So the channel is now exactly that, and says so: /r/youtubevideos, two feeds,
New and Top. The second feed it used to have came from YouTube's Data API with a
key written into the file, and is not coming back -- that key was a credential
belonging to whoever published it, committed to a public repository. The posts
carry their own titles, thumbnails and links, so nothing here needs it.

Two things about the replacement worth knowing:

- **There is no Top worth having in this subreddit, because it does not
  upvote.** Measured back to 2024, 98 of 100 posts score 1 and 2 score 0, so
  Top here is a ranking of a constant and comes back in time order. It is kept
  because it is a real ranking of whatever scores exist, not because it is
  informative here. The subreddit posts about 32 times a day, so New is the
  feed to use.
- **Three posts in a hundred link a channel rather than a video** ("we are
  live", "new video out"), and those are dropped. yt-dlp answers a channel URL
  by walking the channel's whole video list -- measured on the Pi, no output and
  no exit after 100 seconds -- and the player reads yt-dlp in a loop with no
  timeout, so such an item does not fail and does not start. It sits there, and
  the only way out is pressing stop.

  The drop is in `blissflixx.chanutils.reddit`, not in this channel. It was written in
  the channel first, on the measurement that /r/youtubevideos carries these most
  often, and that was the wrong place: /r/Shortfilms has them at about the same
  rate, and a channel added tomorrow gets the filter by going through the same
  `_extract()` every other Reddit channel goes through rather than by
  remembering to copy it.- **Three posts in a hundred link a channel rather than a video** ("we are
  live", "new video out"), and those are dropped. yt-dlp answers a channel URL
  by walking the channel's whole video list -- measured on the Pi, no output and
  no exit after 100 seconds -- and the player reads yt-dlp in a loop with no
  timeout, so such an item does not fail and does not start. It sits there, and
  the only way out is pressing stop.

  The drop is in `blissflixx.chanutils.reddit`, not in this channel. It was written in
  the channel first, on the measurement that /r/youtubevideos carries these most
  often, and that was the wrong place: /r/Shortfilms has them at about the same
  rate, and a channel added tomorrow gets the filter by going through the same
  `_extract()` every other Reddit channel goes through rather than by
  remembering to copy it.

Three posts in a hundred also link something that is not YouTube at all (a
meme, a Twitch VOD, a Suno link). Those are left in. yt-dlp errors on them
quickly and the error is shown, which is a different outcome from the hang
above, and the Twitch one sometimes plays.

What is still wanted is a way to play popular videos without going through Reddit
at all, which is a different feature with a different set of sources to weigh:

- YouTube's own feeds and search, through the bundled yt-dlp. The plumbing is
  already there, since every video play goes through it. The question is
  whether YouTube's own endpoints are reachable and stable enough to depend on,
  which is the same question Reddit's were, once.
- An aggregator that serves a plain list of what's popular, with no account and
  no key. Arctic Shift is one of these for Reddit specifically; the equivalent
  for video is not settled.

Worth deciding on its own terms rather than as a repair. Not before Phoenix.
