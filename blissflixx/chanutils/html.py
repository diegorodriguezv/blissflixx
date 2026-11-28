"""Reading values out of an lxml tree, and decoding entities."""

import html
import html.entities
import re

from lxml.cssselect import CSSSelector


def select_one(tree, expr):
    sel = CSSSelector(expr)
    el = sel(tree)
    if isinstance(el, list) and len(el) > 0:
        return el[0]
    else:
        return None


def select_all(tree, expr):
    sel = CSSSelector(expr)
    return sel(tree)


def get_attr(el, name):
    if el is not None:
        return el.get(name)
    else:
        return None


def get_text(el):
    if el is not None and el.text is not None:
        return el.text.strip()
    else:
        return None


def get_text_content(el):
    if el is not None:
        return el.text_content().strip()
    else:
        return None


def replace_entity(text):
    def fixup(m):
        text = m.group(0)
        if text[:2] == "&#":
            # character reference
            try:
                if text[:3] == "&#x":
                    return chr(int(text[3:-1], 16))
                else:
                    return chr(int(text[2:-1]))
            except ValueError:
                pass
        else:
            # named entity
            try:
                text = chr(html.entities.name2codepoint[text[1:-1]])
            except KeyError:
                pass
            return text  # leave as is

    return re.sub(r"&#?\w+;", fixup, text)
