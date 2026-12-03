from concurrent.futures import ThreadPoolExecutor

from blissflixx import quality
from blissflixx.api.torrent import TorrentPlayItem
from blissflixx.chanutils import get_json, movie_title_year
from blissflixx.chanutils.torrent import subtitle
from blissflixx.playitem import PlayItemList

_SEARCH_URL = "https://yts.lt/api/v2/list_movies.json"

#: The language choices, in the order the website's own menu lists the common
#: ones. "foreign" is everything that is not English, which is how YTS names
#: that half of its catalogue. The API has no language parameter, so these are
#: filters over the pages this channel reads; see _LANGUAGE_PAGES.
_LANGUAGES = [
    ("", "All languages"),
    ("en", "English"),
    ("foreign", "Foreign (not English)"),
    ("fr", "French"),
    ("ja", "Japanese"),
    ("es", "Spanish"),
    ("it", "Italian"),
    ("de", "German"),
    ("zh", "Chinese"),
    ("ko", "Korean"),
    ("hi", "Hindi"),
    ("cn", "Cantonese"),
    ("tr", "Turkish"),
    ("pt", "Portuguese"),
    ("sv", "Swedish"),
    ("ru", "Russian"),
    ("pl", "Polish"),
    ("nl", "Dutch"),
]

#: How many API pages a language feed reads. English is most of the catalogue
#: and fills a list from one page; a foreign film is about half as common; a
#: named language can be a few percent, so it reads more pages to put a screen
#: together. The cap keeps the wait bounded -- these are read in parallel.
_LANGUAGE_PAGES = {"en": 2, "foreign": 3}
_LANGUAGE_PAGES_DEFAULT = 6

#: How many pages are fetched at once. Four is enough to overlap the requests
#: without hitting the API with a burst it may answer by refusing.
_WORKERS = 4

#: The largest list a feed returns. One API page is 50; a language feed reads
#: several, so it keeps the best 50 by seeds rather than growing with the
#: number of pages read.
_MAX_ROWS = 50

_FEEDLIST = [
    {"title": "Latest", "url": "https://yts.lt/api/v2/list_movies.json?limit=50"},
    {
        "title": "Highest Rated",
        "url": "https://yts.lt/api/v2/list_movies.json?sort_by=rating&limit=50",
    },
    {
        "title": "Action",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=action&sort_by=rating&limit=50",
    },
    {
        "title": "Adventure",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=adventure&sort_by=rating&limit=50",
    },
    {
        "title": "Animation",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=animation&sort_by=rating&limit=50",
    },
    {
        "title": "Biography",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=biography&sort_by=rating&limit=50",
    },
    {
        "title": "Comedy",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=comedy&sort_by=rating&limit=50",
    },
    {
        "title": "Crime",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=crime&sort_by=rating&limit=50",
    },
    {
        "title": "Documentary",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=documentary&sort_by=rating&limit=50",
    },
    {
        "title": "Drama",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=drama&sort_by=rating&limit=50",
    },
    {
        "title": "Family",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=family&sort_by=rating&limit=50",
    },
    {
        "title": "Fantasy",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=fantasy&sort_by=rating&limit=50",
    },
    {
        "title": "Film-Noir",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=film-noir&sort_by=rating&limit=50",
    },
    {
        "title": "History",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=history&sort_by=rating&limit=50",
    },
    {
        "title": "Horror",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=horror&sort_by=rating&limit=50",
    },
    {
        "title": "Music",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=music&sort_by=rating&limit=50",
    },
    {
        "title": "Musical",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=musical&sort_by=rating&limit=50",
    },
    {
        "title": "Mystery",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=mystery&sort_by=rating&limit=50",
    },
    {
        "title": "Romance",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=romance&sort_by=rating&limit=50",
    },
    {
        "title": "Sci-Fi",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=sci-fi&sort_by=rating&limit=50",
    },
    {
        "title": "Sport",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=sport&sort_by=rating&limit=50",
    },
    {
        "title": "Thriller",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=thriller&sort_by=rating&limit=50",
    },
    {
        "title": "War",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=war&sort_by=rating&limit=50",
    },
    {
        "title": "Western",
        "url": "https://yts.lt/api/v2/list_movies.json?genre=western&sort_by=rating&limit=50",
    },
]


def name():
    return "YTS Torrents"


def image():
    return "icon.png"


def description():
    return "YTS Torrents Channel (<a target='_blank' href='https://yts.lt'>https://yts.lt</a>)."


def config():
    """
    The channel's own option: which language to show.

    YTS has this menu on its website but not in its API. The filter is applied
    here, over the pages read for a feed; a less common language therefore has
    a shorter list than the website's, which can page through the whole
    catalogue. English is the default, as it is on the site's own menu; All
    languages is still one of the choices.
    """
    return {
        "language": {
            "label": "Language",
            "type": "choice",
            "default": "en",
            "choices": [
                {"value": value, "label": label} for value, label in _LANGUAGES
            ],
            "hint": "Only show films in this language. A less common language "
            "has fewer recent releases, so the list can be shorter.",
        }
    }


def feedlist():
    return _FEEDLIST


def _wanted_language(config):
    """The language code the settings ask for, or "" for all of them."""
    value = (config or {}).get("language") or ""
    return str(value)


#: YTS uses both codes for English in its catalogue, and its own menu lists
#: "en" and "eng" separately. To anyone choosing "English" they are one thing.
_ENGLISH = {"en", "eng"}


def _matches_language(movie, language):
    """Whether a movie is in the chosen language."""
    if not language:
        return True
    code = str(movie.get("language") or "").lower()
    if language == "en":
        return code in _ENGLISH
    if language == "foreign":
        return code not in _ENGLISH
    return code == language


def _page_url(url, page):
    separator = "&" if "?" in url else "?"
    return url + separator + "page=%d" % page


def _fetch_pages(url, pages):
    """Several pages of one feed, read together."""
    if pages <= 1:
        return [get_json(url)]
    urls = [_page_url(url, page) for page in range(1, pages + 1)]
    with ThreadPoolExecutor(max_workers=min(_WORKERS, pages)) as pool:
        return list(pool.map(get_json, urls))


def _movies(data):
    if not isinstance(data, dict):
        return []
    body = data.get("data")
    if not isinstance(body, dict):
        return []
    movies = body.get("movies")
    return movies if isinstance(movies, list) else []


def _movies_in(data, language):
    return [
        movie
        for movie in _movies(data)
        if isinstance(movie, dict) and _matches_language(movie, language)
    ]


def feed(idx, config=None):
    language = _wanted_language(config)
    url = _FEEDLIST[idx]["url"]
    if not language:
        return _rows(_movies(get_json(url)))
    pages = _LANGUAGE_PAGES.get(language, _LANGUAGE_PAGES_DEFAULT)
    return _rows(
        [
            movie
            for data in _fetch_pages(url, pages)
            for movie in _movies_in(data, language)
        ]
    )


def search(q, config=None):
    params = {"query_term": q, "limit": 50}
    data = get_json(_SEARCH_URL, params=params)
    return _rows(_movies_in(data, _wanted_language(config)))


def _extract(data, language=None):
    """The rows for one API answer, optionally only one language."""
    return _rows(_movies_in(data, language))


def _rows(rtree):
    results = []
    seen = set()
    for r in rtree:
        key = r.get("id") or r.get("imdb_code") or r.get("title_long")
        if key in seen:
            continue
        seen.add(key)
        if "torrents" not in r:
            continue
        torrent = _choose(r["torrents"], quality.max_height())
        title = r["title_long"]
        img = r["medium_cover_image"]
        # Proxy
        img = "https://img.yts.lt" + img[14:]
        url = torrent["url"]
        size = torrent["size"]
        seeds = torrent["seeds"]
        peers = torrent["peers"]
        st = torrent["quality"] + " · " + subtitle(size, seeds, peers)
        rating = str(r["rating"])
        if rating[-1] == "0":
            rating = rating[:-1]
        imdb = (
            "<a target='_blank' href='http://www.imdb.com/title/"
            + r["imdb_code"]
            + "/'>IMDB Rating: "
            + rating
            + "</a>"
        )
        synopsis = imdb
        subs = movie_title_year(title)
        subs["imdb"] = r["imdb_code"]
        result = (int(seeds), title, img, url, st, synopsis, subs)
        results.append(result)
    results.sort(key=lambda x: x[0], reverse=True)
    pil = PlayItemList()
    for result in results[:_MAX_ROWS]:
        (seeds, title, img, url, st, synopsis, subs) = result
        pil.add(TorrentPlayItem(title, img, url, st, synopsis, subs))
    return pil


#: Which quality a release is played at, best first. 1080p is what this
#: hardware decodes in hardware and what a television wants; 720p is the step
#: down, not the default. 2160p is left out because a Pi 3 cannot decode it.
_PREFERRED = ("1080p", "720p")

#: The heights in those labels, for ordering against the installation ceiling.
_HEIGHTS = {"2160p": 2160, "4K": 2160, "1080p": 1080, "720p": 720, "480p": 480}


def _choice_order(max_height):
    """
    The qualities to try, given the installation's ceiling.

    Under the ceiling comes first, best first; above it follows, smallest
    first, so a 480p ceiling takes 720p rather than 1080p when those are the
    only two a release has. A film is never hidden for being too large.
    """
    if not max_height:
        return _PREFERRED
    under = [q for q in _PREFERRED if _HEIGHTS.get(q, 0) <= max_height]
    over = [q for q in _PREFERRED if _HEIGHTS.get(q, 0) > max_height]
    return tuple(under + sorted(over, key=lambda q: _HEIGHTS.get(q, 0)))


def _choose(torrlist, max_height=0):
    """
    The torrent to play, preferring 1080p over a smaller file.

    This used to take the smallest torrent, which is 720p whenever a release has
    both -- a lower quality, and often fewer seeds as well: measured on one
    film, 720p had 2 seeds where 1080p had 9. The installation's maximum
    quality reorders that preference; it does not remove a release.
    """
    for quality in _choice_order(max_height):
        for torrent in torrlist:
            if torrent.get("quality") == quality:
                return torrent
    return _smallest_size(torrlist)


def _smallest_size(torrlist):
    size = torrlist[0]["size_bytes"]
    torrent = torrlist[0]
    for t in torrlist:
        if t["size_bytes"] < size:
            size = t["size_bytes"]
            torrent = t
    return torrent
