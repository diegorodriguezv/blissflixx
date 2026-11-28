from .controller import PlaybackController, playback

#: One release: the singleton used to be called Player. The name stays
#: importable from here while callers move to `playback`.
Player = playback
