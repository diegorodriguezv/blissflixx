"""HTTP for channels: get, post, and JSON/DOM conveniences.

The timeout defaults to 20 seconds and can be raised with BF_TIMEOUT, so a
stalled host cannot hold a CherryPy request thread.
"""

import os
import random
import urllib.parse

import lxml.html
import requests
from lxml.cssselect import CSSSelector

# The CORS proxy is dead: this App Engine instance dates from 2019 and is long
# gone. Nothing in BlissFlixx passes proxy=True, so this path is never taken.
# It is kept, rather than removed, because get() and post() expose proxy= as
# part of this module's public surface and community channels in plugins/ may
# still pass it. Do not add new callers.
_PROXY_LIST = [{"url": "http://blissflixx-proxy1.appspot.com"}]

# Default network timeout in seconds. Without this a stalled remote host blocks
# a CherryPy request thread indefinitely. Override with BF_TIMEOUT if a slow
# link needs longer.
try:
    _TIMEOUT = float(os.environ.get("BF_TIMEOUT", "20"))
except ValueError:
    _TIMEOUT = 20.0


class HttpError(Exception):
    """
    A host answered, but not with something a channel can use.

    Its own type so the API can tell a site being down from a bug in a channel:
    the first is a 503 with a sentence, the second is a traceback. The message
    names the URL and the status, which is what a person can act on; the
    request's headers are not part of it.
    """


_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "accept-language": "en-GB,en-US;q=0.8,en;q=0.6",
    "cache-control": "max-age=0",
    "user-agent": "Mozilla/5.0 (page) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/37.0.2062.120 Safari/537.36",
    #'Client-ID':'tq6hq1srip0i37ipzuscegt7viex9fh'   # Just for Twitch API
}


def _get_proxy_url():
    global _PROXY_LIST
    if _PROXY_LIST is None:
        _PROXY_LIST = get_json("http://blissflixx.rocks/feeds/proxies.json")
    p = random.randint(0, len(_PROXY_LIST) - 1)
    return _PROXY_LIST[p]["url"]


def _get_proxy_headers(headers):
    headers = headers.copy()
    headers["origin"] = "blissflixx"
    return headers


def get(url, params=None, proxy=False, session=None, headers=None, timeout=None):
    if not headers:
        headers = _HEADERS
    else:
        headers = headers.copy()
        headers.update(_HEADERS)
    if proxy:
        if params is not None:
            utfparams = {}
            for k, v in params.items():
                utfparams[k] = str(v).encode("utf-8")
            url = url + "?" + urllib.parse.urlencode(utfparams)
        params = {"url": url}
        url = _get_proxy_url()
        headers = _get_proxy_headers(headers)

    if session is None:
        session = new_session()
    r = session.get(url, params=params, headers=headers, timeout=timeout or _TIMEOUT)
    if r.status_code >= 300:
        raise HttpError(
            "Request to '" + url + "' returned " + str(r.status_code)
        )
    return r


def post(url, payload, proxy=False, session=None, timeout=None):
    headers = _HEADERS

    if proxy:
        payload["__url__"] = url
        url = _get_proxy_url()
        headers = _get_proxy_headers(headers)

    if session is None:
        session = new_session()
    r = session.post(url, data=payload, headers=headers, timeout=timeout or _TIMEOUT)
    if r.status_code >= 300:
        raise HttpError(
            "Request to '" + url + "' returned " + str(r.status_code)
        )

    return r


def post_doc(url, payload, **kwargs):
    r = post(url, payload, **kwargs)
    return lxml.html.fromstring(r.text)


def post_json(url, payload, **kwargs):
    r = post(url, payload, **kwargs)
    return r.json()


def get_doc(url, params=None, **kwargs):
    r = get(url, params=params, **kwargs)
    return lxml.html.fromstring(r.text)


def get_json(url, params=None, **kwargs):
    r = get(url, params=params, **kwargs)
    return r.json()


def new_session():
    return requests.session()
