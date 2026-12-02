from blissflixx import quality
from blissflixx.api.torrent import TorrentPlayItem
from blissflixx.chanutils import get_json, movie_title_year
from blissflixx.chanutils.torrent import subtitle
from blissflixx.playitem import PlayItemList

_SEARCH_URL = "https://yts.lt/api/v2/list_movies.json"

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


def feedlist():
    return _FEEDLIST


def feed(idx):
    data = get_json(_FEEDLIST[idx]["url"])
    return _extract(data)


def search(q):
    params = {"query_term": q, "limit": 50}
    data = get_json(_SEARCH_URL, params=params)
    return _extract(data)


def _extract(data):
    results = []
    if "data" not in data:
        return results
    if "movies" not in data["data"]:
        return results
    rtree = data["data"]["movies"]
    for r in rtree:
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
    for result in results:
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
