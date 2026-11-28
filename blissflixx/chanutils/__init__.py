"""Shared helpers for channels: networking, HTML, titles, display formatting.

`get`/`post` and their JSON and DOM forms, the selector helpers, release-name
parsing, and the small formatting functions. Split by concern; this package
re-exports the names channels have always imported from it.
"""

from .format import byte_size, convert_date, convert_duration, number_commas
from .html import (
    get_attr,
    get_text,
    get_text_content,
    replace_entity,
    select_all,
    select_one,
)
from .http import get, get_doc, get_json, new_session, post, post_doc, post_json
from .text import (
    file_name_in_path,
    movie_title_year,
    release_kind,
    series_season_episode,
    title_query,
    without_year,
)
from .url import UrlInfo

__all__ = [
    "UrlInfo",
    "byte_size",
    "convert_date",
    "convert_duration",
    "file_name_in_path",
    "get",
    "get_attr",
    "get_doc",
    "get_json",
    "get_text",
    "get_text_content",
    "movie_title_year",
    "new_session",
    "number_commas",
    "post",
    "post_doc",
    "post_json",
    "release_kind",
    "replace_entity",
    "select_all",
    "select_one",
    "series_season_episode",
    "title_query",
    "without_year",
]
