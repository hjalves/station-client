import asyncio

import pytest

from station_client.gemini import Response
from station_client.station import BASE, Station, StationError

PAGES = {
    "/u/0123456789abcdef0123456789abcdef":
        "=>/u 👽 u\nhi\n\n1 hour ago\n### Actions\n=>/r/0123 💬 Reply\n=>/t/0123 👍 Thumb\n",
    "/u": "### 👽 u\n### Actions\n=>/unfollow/u ❌ Unfollow\n=>/follow/u ✅ Follow\n",
    "/x": "### Actions\n=>/join 👋 Join Station\n",
}


class FakeClient:
    def __init__(self):
        self.requests = []

    async def request(self, url, follow_redirects=True):
        self.requests.append(url)
        path, _, query = url.removeprefix(BASE[:-1]).partition("?")
        if path in PAGES:
            return Response(url, 20, "text/gemini", PAGES[path].encode())
        if path.startswith("/r/"):
            return Response(url, 30, "/u") if query else Response(url, 10, "Your reply")
        return Response(url, 30, "/u")


def run(coro):
    return asyncio.run(coro)


def test_reply_answers_prompt():
    c = FakeClient()
    run(Station(c).reply("/u/0123456789abcdef0123456789abcdef", "hello there!"))
    assert c.requests[-2:] == [BASE + "r/0123", BASE + "r/0123?hello%20there%21"]


def test_follow_skips_unfollow():
    c = FakeClient()
    run(Station(c).follow("u"))
    assert c.requests[-1] == BASE + "follow/u"


def test_missing_action_explains():
    with pytest.raises(StationError, match="Join Station.*no client certificate"):
        run(Station(FakeClient()).reply("/x", "hi"))
