import time

from blissflixx import playquality, quality
from blissflixx.chanutils import get_json
from blissflixx.playitem import PlayItem, PlayItemList

_API = {
    "channels": "https://iptv-org.github.io/api/channels.json",
    "streams": "https://iptv-org.github.io/api/streams.json",
    "logos": "https://iptv-org.github.io/api/logos.json",
    "guides": "https://iptv-org.github.io/api/guides.json",
    "categories": "https://iptv-org.github.io/api/categories.json",
    "languages": "https://iptv-org.github.io/api/languages.json",
    "countries": "https://iptv-org.github.io/api/countries.json",
}

# The upstream payloads are static but large, and every feed/search call needs
# them, so keep both the downloaded payloads and the indexes derived from them
# around for a while instead of refetching and re-parsing on each request.
_CACHE = {}
_CACHE_TTL = 60 * 60

# guides.json is ~26MB and takes far longer than the default request timeout to
# pull down on a slow link, so it gets its own generous timeout and is only ever
# fetched for the language feeds.
_GUIDES_TIMEOUT = 300


def _cached(key, builder):
    entry = _CACHE.get(key)
    if entry and time.monotonic() - entry[0] < _CACHE_TTL:
        return entry[1]
    data = builder()
    _CACHE[key] = (time.monotonic(), data)
    return data


def _get_cached(key, **kwargs):
    return _cached(key, lambda: get_json(_API[key], **kwargs))


#: The stable name comes from the filter, not from the position: the full
#: catalogue is rebuilt whenever it changes, so a country inserted alphabetically
#: shifts every later index. A link with ?name=country-at then still opens
#: Austria, while the index in the same link is only what it was that day.
_FEEDLIST = [
    {"title": "Colombia", "name": "country-co", "group": "Countries", "filter": {"country": "CO"}},
    {"title": "Great Britain", "name": "country-uk", "group": "Countries", "filter": {"country": "UK"}},
    {"title": "China", "name": "country-cn", "group": "Countries", "filter": {"country": "CN"}},
    {"title": "India", "name": "country-in", "group": "Countries", "filter": {"country": "IN"}},
    {"title": "Indonesia", "name": "country-id", "group": "Countries", "filter": {"country": "ID"}},
    {"title": "Pakistan", "name": "country-pk", "group": "Countries", "filter": {"country": "PK"}},
    {"title": "Nigeria", "name": "country-ng", "group": "Countries", "filter": {"country": "NG"}},
    {"title": "Brazil", "name": "country-br", "group": "Countries", "filter": {"country": "BR"}},
    {"title": "Bangladesh", "name": "country-bd", "group": "Countries", "filter": {"country": "BD"}},
    {"title": "Russia", "name": "country-ru", "group": "Countries", "filter": {"country": "RU"}},
    {"title": "Mexico", "name": "country-mx", "group": "Countries", "filter": {"country": "MX"}},
    {"title": "United States", "name": "country-us", "group": "Countries", "filter": {"country": "US"}},
    {"title": "Spanish", "name": "language-es", "group": "Languages", "filter": {"language": "es"}},
    {"title": "English", "name": "language-en", "group": "Languages", "filter": {"language": "en"}},
    {"title": "French", "name": "language-fr", "group": "Languages", "filter": {"language": "fr"}},
    {"title": "German", "name": "language-de", "group": "Languages", "filter": {"language": "de"}},
    {"title": "Japanese", "name": "language-ja", "group": "Languages", "filter": {"language": "ja"}},
    {"title": "Portuguese", "name": "language-pt", "group": "Languages", "filter": {"language": "pt"}},
]
_MAXRESULTS = 300

#: Categories that do not get a menu entry. "xxx" is the catalogue's adult
#: category; this channel has no adult feed and is not gaining one.
_SKIP_CATEGORIES = {"xxx"}


def name():
    # No leading slash. It has been here since the channel was first written in
    # 2023 and it is not a convention: of the fifteen channel names this is the
    # only one that starts with anything but a letter, so it reads as a typo
    # that made it onto the menu. Nothing keys off the name -- channels are
    # addressed by chid everywhere -- so dropping it is safe.
    return "iptv-org"


def image():
    return "icon.png"


def description():
    return "Collection of publicly available IPTV channels from all over the world (<a target='_blank' href='https://iptv-org.github.io'>https://iptv-org.github.io</a>). IPTV = Internet Protocol TeleVision."


def feedlist():
    """
    The feeds the channel page starts with.

    Kept static and small so building the installed-channel list never needs
    the catalogue: this is the curated set that has always been here, and the
    full list of countries and categories is asked for when the channel page
    opens. See feedlist_full().
    """
    return _FEEDLIST


def _other_country_feeds():
    known = {
        f["filter"]["country"] for f in _FEEDLIST if "country" in f["filter"]
    }
    rows = []
    for country in _get_cached("countries"):
        code = country.get("code")
        if not code or code in known:
            continue
        rows.append(
            {
                "title": country.get("name") or code,
                "name": "country-" + code.lower(),
                "group": "More countries",
                "filter": {"country": code},
            }
        )
    rows.sort(key=lambda feed: feed["title"].lower())
    return rows


def _category_feeds():
    rows = []
    for category in _get_cached("categories"):
        cid = category.get("id")
        if not cid or cid in _SKIP_CATEGORIES:
            continue
        rows.append(
            {
                "title": category.get("name") or cid,
                "name": "category-" + cid.lower(),
                "group": "Categories",
                "filter": {"category": cid},
            }
        )
    rows.sort(key=lambda feed: feed["title"].lower())
    return rows


def _full_feeds():
    # The curated feeds keep their indices: a route saved before the dropdown
    # existed still opens the same country or language. The rest follows.
    feeds = list(_FEEDLIST)
    feeds.extend(_other_country_feeds())
    feeds.extend(_category_feeds())
    return feeds


def _feeds():
    try:
        return _cached("full_feeds", _full_feeds)
    except Exception:
        # The catalogue cannot be reached. The curated feeds still open the
        # channel; the feed itself will report the error.
        return _FEEDLIST


def feedlist_full():
    """Every country and category, for the channel page's dropdown."""
    return _feeds()


def _build_logo_index():
    """logos.json maps channel id -> logo entries; some channels have several."""
    index = {}
    for logo in _get_cached("logos"):
        chid = logo.get("channel")
        url = logo.get("url")
        if not chid or not url:
            continue
        current = index.get(chid)
        # prefer logos the project actually ships, then raster over vector,
        # then the highest resolution
        rank = (
            bool(logo.get("in_use")),
            logo.get("format") != "SVG",
            logo.get("width") or 0,
        )
        if current is None or rank > current[0]:
            index[chid] = (rank, url)
    return {chid: url for chid, (_, url) in index.items()}


def _build_language_index():
    """guides.json is the only remaining source of per-channel language."""
    index = {}
    for guide in _get_cached("guides", timeout=_GUIDES_TIMEOUT):
        chid = guide.get("channel")
        lang = guide.get("lang")
        if not chid or not lang:
            continue
        index.setdefault(chid, set()).add(lang)
    return index


def _language_index():
    return _cached("language_index", _build_language_index)


def load_all_streams():
    """link each of the streams with it's corresponding channel"""
    streams = _get_cached("streams")
    channels = _get_cached("channels")
    logos = _cached("logo_index", _build_logo_index)
    # guides.json is only wanted by the language feeds, and pulling it costs
    # far more than the rest combined, so leave it out unless one is asked for
    languages = _CACHE.get("language_index")
    languages = languages[1] if languages else None
    channels_idx = {ch["id"]: ch for ch in channels}
    num_channels_added = 0
    for stream in streams:
        if stream["channel"] and stream["channel"] in channels_idx:
            info = channels_idx[stream["channel"]]
            # these two fields were dropped from channels.json upstream, so
            # re-attach them from the sources that still carry them
            info["logo"] = logos.get(stream["channel"])
            if languages is not None:
                info["languages"] = languages.get(stream["channel"], set())
            stream["channel_info"] = info
            num_channels_added += 1
    return streams


def _feed_index_by_name(idx, name, feeds):
    """
    The feed a route names, by its stable name first.

    The catalogue is rebuilt when it changes and its countries and categories
    are sorted, so an index saved in a link can point at a different country a
    week later. The name is the country code or category id and does not move.
    The index is still accepted, because a link written before the names, or a
    stale name, has nothing else to go on.
    """
    if name:
        name = str(name)
        for i, feed in enumerate(feeds):
            if feed.get("name") == name:
                return i
        lowered = name.lower()
        for i, feed in enumerate(feeds):
            if (feed.get("title") or "").lower() == lowered:
                return i
    try:
        i = int(idx)
    except (TypeError, ValueError):
        i = 0
    if i < 0 or i >= len(feeds):
        i = 0
    return i


def feed(idx):
    return _feed_for(_feeds()[idx]["filter"])


def feed_by_name(idx, name):
    """The feed a link names, resolved by its stable name when it has one."""
    feeds = _feeds()
    i = _feed_index_by_name(idx, name, feeds)
    return _feed_for(feeds[i]["filter"])


def _feed_for(filter):
    # only the language feeds need guides.json, so pay for it only there
    if "language" in filter:
        _language_index()
    streams = load_all_streams()
    data = []
    if "country" in filter:
        data = [
            s
            for s in streams
            if "channel_info" in s and s["channel_info"]["country"] == filter["country"]
        ]
    elif "language" in filter:
        data = [
            s
            for s in streams
            if "channel_info" in s
            and filter["language"] in s["channel_info"]["languages"]
        ]
    elif "category" in filter:
        data = [
            s
            for s in streams
            if "channel_info" in s
            and filter["category"] in s["channel_info"].get("categories", [])
        ]
    elif "nsfw" in filter:
        # Kept because the filter is a general mechanism, not because there is a
        # feed using it. The NSFW feed was removed: the whole world list holds
        # exactly one such stream, and it did not play. A menu entry that lists a
        # single dead stream is worse than not offering it.
        data = [
            s
            for s in streams
            if "channel_info" in s and s["channel_info"].get("is_nsfw")
        ]
    return _extract(data)


def search(q):
    streams = load_all_streams()
    result = [
        s
        for s in streams
        if "channel_info" in s and q.lower() in s["channel_info"]["name"].lower()
    ]
    return _extract(result)


def _resolution(value):
    """The number in a quality string, for ordering. Unknown is the lowest."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return int(digits) if digits else 0


def _outcome(url):
    """The last real play of this URL, if it is recent enough to matter."""
    return playquality.latest(url)


def _quality_key(value, max_height):
    """
    Where a source's quality sits, given the installation's ceiling.

    Under the ceiling sorts best first; above it sorts smallest first, so a
    ceiling of 480 uses 576 before 1080 when those are the choices. Without a
    ceiling this is the old best-first order.
    """
    height = _resolution(value)
    if max_height and height > max_height:
        return (1, height)
    return (0, -height)


def _order_streams(streams, max_height=0):
    """
    The mirrors, best first, without removing the ones that failed.

    The order is also the failover order. Quality comes first among the
    sources that have not failed here: a 1080p URL is worth trying before a
    720p one, because the person asked to watch the channel, not the safest
    picture -- unless a maximum quality is set, in which case sources within it
    are tried first and the larger ones remain as fallbacks. Within the same
    quality a source that worked goes first, then the untried. A source that
    failed is last whatever its quality -- the bad ones are tried only after
    everything else.
    """

    def key(stream):
        outcome = _outcome(stream["url"])
        labels = stream.get("labels") or []
        discouraged = ("Geo-blocked" in labels) + ("Not 24/7" in labels)
        qual = _quality_key(stream.get("quality"), max_height)
        if outcome and outcome[0] != "ok":
            # A source that failed here is last whatever it claims to be:
            # trying a 1080p that has already died before a working 720p is
            # how the old four-row list wasted a click.
            return (1, qual, outcome[1], discouraged)
        if outcome:
            # The same quality, a source that worked: newest, then fastest.
            return (0, qual, 0, -outcome[1], outcome[2], discouraged)
        return (0, qual, 1, 0.0, 0.0, discouraged)

    return sorted(streams, key=key)


def _quality_label(streams):
    """
    The quality the channel offers, not the quality of one source.

    "up to 1080p" when the mirrors differ; the plain value when they are all
    the same. The label is about the catalogue, so it keeps naming the best
    quality even while a lower one is the one playing -- the counts say what
    is working.
    """
    values = [
        (_resolution(stream.get("quality")), stream["quality"])
        for stream in streams
        if stream.get("quality")
    ]
    if not values:
        return None
    best = max(values, key=lambda pair: pair[0])[1]
    if len({rank for rank, _value in values}) > 1:
        return "up to %s" % best
    return best


def _counts(streams):
    """
    The channel as a set of sources: total, healthy, tested, fastest healthy.

    A source is "tested" once it has a real play in the journal (a success, a
    failure or a freeze), and "healthy" while its latest real play succeeded.
    A probe is a hint for one play and never appears here; these numbers are
    what this box has actually done, and they change when the person plays.
    """
    total = 0
    healthy = 0
    tested = 0
    fastest = None
    seen = set()
    for stream in streams:
        url = stream.get("url")
        if not url or url in seen:
            continue
        seen.add(url)
        total += 1
        outcome = _outcome(url)
        if outcome is None:
            continue
        tested += 1
        if outcome[0] == "ok":
            healthy += 1
            seconds = outcome[2]
            if fastest is None or seconds < fastest:
                fastest = seconds
    return total, healthy, tested, fastest


def _mark(streams):
    """
    How the channel is doing, in numbers about its sources.

    "closed" and "froze" describe a source, not a channel: a channel with one
    frozen source and three healthy ones is a healthy channel. The counts say
    that without pretending the whole channel is one or the other.
    """
    total, healthy, tested, _fastest = _counts(streams)
    if total == 0:
        return None
    noun = "source" if total == 1 else "sources"
    if tested == 0:
        return "", "%d %s" % (total, noun)
    text = "%d %s · %d healthy · %d tested" % (total, noun, healthy, tested)
    if healthy:
        return "ok", text
    if tested >= total:
        return "bad", text
    return "warn", text


def _channel_rank(streams):
    """Top while a source works, middle while untried ones remain, then last."""
    total, healthy, tested, fastest = _counts(streams)
    if healthy:
        return 0, fastest if fastest is not None else 0.0
    if total and tested >= total:
        # Every source has been tried and none works. This is the only case
        # that goes to the end.
        return 2, 0.0
    return 1, 0.0


def _extract(data):
    """
    One row per channel, with its mirrors behind it.

    A feed used to be one row per stream, so Caracol TV was thirty-five
    identical rows with thirty-five different addresses and a dead one looked
    like a dead channel. The mirrors are kept, ordered, and carried with the
    play instead; see blissflixx/player/player.py for the failover.
    """
    groups = {}
    order = []
    for stream in data:
        if "channel_info" not in stream or not stream.get("channel"):
            continue
        chid = stream["channel"]
        if chid not in groups:
            groups[chid] = []
            order.append(chid)
        groups[chid].append(stream)

    items = []
    for position, chid in enumerate(order):
        streams = _order_streams(groups[chid], quality.max_height())
        info = streams[0]["channel_info"]
        sources = []
        for stream in streams:
            url = stream.get("url")
            if url and url not in sources:
                sources.append(url)
        if not sources:
            continue
        first = streams[0]
        subtitle_strings = []
        quality_text = _quality_label(streams)
        if quality_text:
            subtitle_strings.append(f"quality: <b>{quality_text}</b>")
        if first.get("labels"):
            subtitle_strings.append(f"labels: <b>{' '.join(first['labels'])}</b>")
        if "country" in info:
            subtitle_strings.append(f"country: <b>{info['country']}</b>")
        if info.get("languages"):
            subtitle_strings.append(
                f"languages: <b>{' '.join(sorted(info['languages']))}</b>"
            )
        if "categories" in info and info["categories"]:
            subtitle_strings.append(
                f"categories: <b>{' '.join(info['categories'])}</b>"
            )
        mark = _mark(streams)
        if mark:
            kind, text = mark
            if kind:
                subtitle_strings.append(
                    '<span class="iptv-status %s">%s</span>' % (kind, text)
                )
            else:
                subtitle_strings.append(
                    '<span class="iptv-status">%s</span>' % text
                )
        subtitle = " - ".join(subtitle_strings)
        item = PlayItem(info["name"], info.get("logo"), sources[0], subtitle)
        item.sources = sources
        items.append((_channel_rank(streams), position, item))

    items.sort(key=lambda row: (row[0][0], row[0][1], row[1]))
    results = PlayItemList()
    for _rank, _position, item in items[:_MAXRESULTS]:
        results.add(item)
    return results
