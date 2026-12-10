"""Client for Station (gemini://station.martinrue.com/), with a small Gemini client underneath."""

from .gemini import Client, GeminiError, Response, TofuError, with_query
from .station import Post, Profile, Reply, Station, StationError, Thread
from .cli import main

__all__ = ["Client", "GeminiError", "Post", "Profile", "Reply", "Response", "Station",
           "StationError", "Thread", "TofuError", "main", "with_query"]
