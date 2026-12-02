"""
A channel source that is down is a sentence, not a traceback.

Feeds, searches and show pages all go through one funnel in the API. Before
that, only a busy Reddit archive was translated; a site that answered 403 or
could not be reached raised a bare exception, and the person was shown the
server's traceback. Network failures are now 503 with a short message, a bug
inside a channel is still a 500.
"""

import pytest
from requests import ConnectionError

import blissflixx.api.channels as api_channels
from blissflixx.api.common import ApiError
from blissflixx.chanutils.http import HttpError
from blissflixx.chanutils.reddit import ArchiveBusy


class TestTheFunnel:
    def test_rows_pass_through_unchanged(self):
        rows = ["one", "two"]
        assert api_channels._reading_a_feed(lambda: rows) == rows

    def test_a_busy_archive_keeps_its_own_words(self):
        def busy():
            raise ArchiveBusy("The Reddit archive is busy. Try again in a minute.")

        with pytest.raises(ApiError) as caught:
            api_channels._reading_a_feed(busy)
        assert caught.value.status == ApiError._SERVICE_UNAVAILABLE
        assert "Reddit archive is busy" in str(caught.value)

    def test_an_error_status_is_a_service_problem(self):
        def down():
            raise HttpError("Request to 'https://example/x' returned 403")

        with pytest.raises(ApiError) as caught:
            api_channels._reading_a_feed(down)
        assert caught.value.status == ApiError._SERVICE_UNAVAILABLE
        assert "Could not read that channel right now" in str(caught.value)
        assert "403" in str(caught.value)

    def test_a_host_that_cannot_be_reached_is_a_service_problem(self):
        def offline():
            raise ConnectionError("no route to host")

        with pytest.raises(ApiError) as caught:
            api_channels._reading_a_feed(offline)
        assert caught.value.status == ApiError._SERVICE_UNAVAILABLE
        assert "no route to host" in str(caught.value)

    def test_a_bug_in_a_channel_is_still_a_bug(self):
        def broken():
            raise ValueError("this channel's parser is wrong")

        with pytest.raises(ValueError):
            api_channels._reading_a_feed(broken)


class TestTheShowPage:
    def test_showmore_uses_the_same_funnel(self, monkeypatch):
        class Channel:
            def showmore(self, link, config=None):
                raise ConnectionError("no route to host")

        class Installed:
            def getChannel(self, chid):
                return Channel()

            def getChannelConfig(self, chid):
                return {}

        monkeypatch.setattr(api_channels, "get_installed", lambda: Installed())
        with pytest.raises(ApiError) as caught:
            api_channels.showmore("bfch_demo", "showmore://demo")
        assert caught.value.status == ApiError._SERVICE_UNAVAILABLE
