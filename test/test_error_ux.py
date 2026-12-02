"""
The words an error is shown with, from one parser.

The full error page and the subtitle search both put a server answer on screen,
the second one inside the page so the fields and Retry stay. They used to carry
their own copies of the parsing and had drifted: a 404 was "Not found" on one
and "Something went wrong" on the other. ``Utils.errorParts`` is now the only
copy, and these run it the way the pages do.
"""

import json
import pathlib
import shutil
import subprocess

import pytest

from blissflixx import paths


def _parts(err):
    if shutil.which("node") is None:
        pytest.skip("node is not installed here")
    html = pathlib.Path(paths.HTML_PATH)
    utils = (html / "js" / "Utils.js").read_text()
    script = """
    %s
    console.log(JSON.stringify(Utils.errorParts(%s)));
    """ % (
        utils,
        json.dumps(err),
    )
    proc = subprocess.run(
        ["node", "-e", script], capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip())


def _created(type_, msg):
    """The string createError() builds, without needing a browser."""
    from urllib.parse import quote

    return "/" + quote(type_, safe="") + "/" + quote(msg, safe="")


class TestTheWords:
    def test_a_busy_dependency_is_a_service_problem(self):
        parts = _parts(_created("error: 503", "The Reddit archive is busy"))
        assert parts["title"] == "Service unavailable"
        assert parts["summary"] == "The Reddit archive is busy"
        assert parts["details"] == ""
        assert parts["offline"] is False

    def test_a_missing_thing_is_not_found_everywhere(self):
        parts = _parts(_created("error: 404", "No show found for 'x'."))
        assert parts["title"] == "Not found"

    def test_a_timeout_says_so(self):
        parts = _parts(_created("timeout", "The server did not answer"))
        assert parts["title"] == "Request timed out"
        assert parts["summary"] == "The server did not answer"

    def test_offline_is_its_own_state(self):
        parts = _parts(_created("offline", "offline"))
        assert parts["offline"] is True
        assert "not running" in parts["title"]

    def test_a_traceback_is_a_summary_and_details(self):
        text = 'Traceback (most recent call last):\n  File "x", line 1\nboom'
        parts = _parts(_created("error: 500", text))
        assert parts["title"] == "Something went wrong"
        assert parts["summary"] == "Traceback (most recent call last):"
        assert parts["details"] == text

    def test_an_empty_answer_still_says_something(self):
        parts = _parts(_created("error: 400", ""))
        assert parts["summary"] == "An unexpected error occurred."


class TestOneParser:
    def test_the_error_page_uses_it(self):
        source = (pathlib.Path(paths.HTML_PATH) / "pages" / "error.html").read_text()
        assert "Utils.errorParts(" in source
        assert "parseRpcError" not in source

    def test_the_subtitle_search_uses_it(self):
        source = (
            pathlib.Path(paths.HTML_PATH) / "pages" / "subsearch.html"
        ).read_text()
        assert "Utils.errorParts(" in source
        assert "parseRpcError" not in source
