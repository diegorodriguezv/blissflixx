"""Compatibility module: the playback controller lives in controller.py.

This file exists for one release because something outside the repository may
import the old path. Inside the repository the new path is the only one used,
and **patch targets must name** ``blissflixx.player.controller``: patching a
name here rebinds it in this module, not in the code that uses it.

``Player`` was the old name of the singleton :data:`~.controller.playback`;
``_Player`` was its class, now :class:`~.controller.PlaybackController`.
"""

from .controller import PlaybackController, playback

_Player = PlaybackController
Player = playback
