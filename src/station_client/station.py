"""Station (gemini://station.martinrue.com/) on top of the Gemini client.

Reading is anonymous. Writing (posting, replying, thumbs, following) needs the client
certificate of a Station identity. Those action links only appear on pages fetched with
that certificate, so actions are found by their label on the page rather than by
hard-coded URLs.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from urllib.parse import quote, urljoin

from . import gemtext
from .gemini import Client, GeminiError, Response, with_query
from .gemtext import Heading, Link, Text

BASE = "gemini://station.martinrue.com/"

USER_PATH = re.compile(r"^/([^/?#\s]+)$")
POST_PATH = re.compile(r"^/([^/?#\s]+)/([0-9a-f]{32})$")
POST_STATS = re.compile(
    r"💬\s*(?:(?P<replies>\d+) Repl(?:y|ies) · (?P<thumbs>\d+) Thumbs? · (?P<age>.+)"
    r"|In reply to (?P<parent>\S+))"
)
AGE = r"(?:\d+ \w+ ago|just now|now)"
REPLY_END = re.compile(rf"^(?P<text>.*?)\s*·\s*(?P<age>{AGE})$")
THREAD_META = re.compile(rf"^(?P<age>{AGE})(?:\s*·\s*👍\s*(?P<thumbed>.*))?$")
TINYLOG_DATE = re.compile(r"^## (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC\s*$")
TINYLOG_STATS = re.compile(
    r"^=>\s*(?P<url>\S+)\s+·\s*(?P<replies>\d+) Repl(?:y|ies)\s*·\s*(?P<thumbs>\d+) Thumbs?\s*$"
)
DOCKED = re.compile(r"^/([^/?#\s]+)$")
DOCKED_LABEL = re.compile(r"(?P<name>\S+) docked ⏱ (?P<age>.+)$")
DIAGNOSTICS = re.compile(r"Docked: (?P<docked>\d+) · 💬 Logs: (?P<logs>\d+)")
PROFILE_STATS = re.compile(
    r"Followers (?P<followers>\d+) · Following (?P<following>\d+) · "
    r"Logs (?P<logs>\d+) · Docked (?P<docked>.+)"
)


class StationError(GeminiError):
    pass


class CertificateRequired(StationError):
    pass


@dataclass
class Post:
    author: str
    icon: str
    text: str
    path: str
    age: str = ""
    replies: int | None = None
    thumbs: int | None = None
    in_reply_to: str | None = None  # search results: a reply inside that user's post
    thumbed_by: list[str] = field(default_factory=list)
    created: dt.datetime | None = None  # only known from tinylogs (minute precision, UTC)

    @property
    def id(self) -> str:
        return self.path.rsplit("/", 1)[-1]


@dataclass
class Reply:
    author: str
    icon: str
    text: str
    age: str = ""


@dataclass
class Thread:
    post: Post
    links: list[str]
    actions: list[Link]
    replies: list[Reply]


@dataclass
class Docked:
    """A capsuleer who joined recently ("Docking Bay Activity")."""

    name: str
    age: str


@dataclass
class FrontPage:
    posts: list[Post]
    docked: list[Docked]
    # "Station Diagnostics": capsuleers who ever joined, and logs (posts) in total.
    docked_total: int | None = None
    logs_total: int | None = None


@dataclass
class Profile:
    name: str
    icon: str
    about: list[str]
    followers: int | None
    following: int | None
    logs: int | None
    docked: str
    links: list[str]
    actions: list[Link]
    posts: list[Post]
    bio: str = ""  # the "👋" line
    location: str = ""  # the "🌍" line

    @property
    def link(self) -> str:
        """The capsuleer's own link (Station shows at most one)."""
        return self.links[0] if self.links else ""


def _author(link: Link) -> tuple[str, str] | None:
    """'=>/dk ☄️ dk' -> ('dk', '☄️')"""
    m = USER_PATH.match(link.url)
    if m and link.label.endswith(m[1]):
        return m[1], link.label[: -len(m[1])].strip()
    return None


def _join(lines: list[str]) -> str:
    return "\n".join(lines).strip()


def parse_posts(lines: list[gemtext.Line]) -> list[Post]:
    """Posts in a feed, profile or search page: author link, text, stats link."""
    posts, cur = [], None
    for line in lines:
        if isinstance(line, Link):
            author = _author(line)
            stats = POST_STATS.search(line.label) if POST_PATH.match(line.url) else None
            if author:
                cur = (*author, [])
            elif cur and stats:
                posts.append(
                    Post(
                        author=cur[0],
                        icon=cur[1],
                        text=_join(cur[2]),
                        path=line.url,
                        age=(stats["age"] or "").strip(),
                        replies=int(stats["replies"]) if stats["replies"] else None,
                        thumbs=int(stats["thumbs"]) if stats["thumbs"] else None,
                        in_reply_to=stats["parent"],
                    )
                )
                cur = None
            else:
                cur = None
        elif isinstance(line, Text) and cur:
            cur[2].append(line.text)
        elif isinstance(line, Heading):
            cur = None
    return posts


def _sections(lines: list[gemtext.Line]) -> list[tuple[str, list[gemtext.Line]]]:
    """Split at headings; the part before the first heading is named ''."""
    out: list[tuple[str, list[gemtext.Line]]] = [("", [])]
    for line in lines:
        if isinstance(line, Heading):
            out.append((line.text, []))
        else:
            out[-1][1].append(line)
    return out


def _section(sections, name: str) -> list[gemtext.Line]:
    for title, body in sections:
        if title.casefold() == name.casefold():
            return body
    return []


def parse_thread(lines: list[gemtext.Line], path: str = "") -> Thread:
    sections = _sections(lines)
    head = sections[0][1]
    author, icon, body, age, thumbed = "", "", [], "", []
    for line in head:
        if isinstance(line, Link) and not author and (a := _author(line)):
            author, icon = a
        elif isinstance(line, Text) and author:
            body.append(line.text)
    # The last non-blank text line is "<age> · 👍 name, name".
    while body and not body[-1].strip():
        body.pop()
    if body and (m := THREAD_META.match(body[-1].strip())):
        body.pop()
        age = m["age"]
        thumbed = [n.strip() for n in (m["thumbed"] or "").split(",") if n.strip()]

    replies: list[Reply] = []
    for title, sec in sections[1:]:
        if not re.match(r"\d+ Repl(y|ies)$", title):
            continue
        cur = None
        for line in sec:
            if isinstance(line, Link) and (a := _author(line)):
                cur = (*a, [])
            elif isinstance(line, Text) and cur:
                if m := REPLY_END.match(line.text):
                    cur[2].append(m["text"])
                    replies.append(Reply(cur[0], cur[1], _join(cur[2]), m["age"]))
                    cur = None
                else:
                    cur[2].append(line.text)

    post = Post(author, icon, _join(body), path, age=age, replies=len(replies),
                thumbs=len(thumbed), thumbed_by=thumbed)
    return Thread(
        post=post,
        links=[link.url for link in gemtext.links(_section(sections, "Links"))],
        actions=gemtext.links(_section(sections, "Actions")),
        replies=replies,
    )


def parse_tinylog(source: str, base: str = BASE) -> list[Post]:
    """A user's tinylog (/<name>/tinylog): every post, newest first, with UTC timestamps.

    Works on raw lines, not gemtext, because post text may contain lines that look like
    markup (quotes, links) and must be kept verbatim.
    """
    author, posts, cur = "", [], None

    def finish(stats):
        created, body = cur
        while body and not body[-1].strip():
            body.pop()
        path = "/" + stats["url"].removeprefix(base).lstrip("/")
        posts.append(Post(author=author or path.split("/")[1], icon="", text=_join(body),
                          path=path, replies=int(stats["replies"]),
                          thumbs=int(stats["thumbs"]), created=created))

    for line in source.splitlines():
        if not author and cur is None and line.startswith("author:"):
            author = line.removeprefix("author:").strip()
        elif m := TINYLOG_DATE.match(line):
            cur = (dt.datetime.strptime(m[1], "%Y-%m-%d %H:%M").replace(tzinfo=dt.UTC), [])
        elif cur is not None:
            if (m := TINYLOG_STATS.match(line)) and POST_PATH.match(
                "/" + m["url"].removeprefix(base).lstrip("/")
            ):
                finish(m)
                cur = None
            else:
                cur[1].append(line)
    return posts


def parse_front_page(lines: list[gemtext.Line]) -> FrontPage:
    sections = _sections(lines)
    posts = parse_posts(_section(sections, "Latest Station Activity") or sections[0][1])
    docked = []
    for line in gemtext.links(_section(sections, "Docking Bay Activity")):
        m, label = DOCKED.match(line.url), DOCKED_LABEL.search(line.label)
        if m and label and label["name"] == m[1]:
            docked.append(Docked(m[1], label["age"].strip()))
    totals = None
    for line in _section(sections, "Station Diagnostics"):
        if isinstance(line, Text) and (totals := DIAGNOSTICS.search(line.text)):
            break
    return FrontPage(
        posts=posts,
        docked=docked,
        docked_total=int(totals["docked"]) if totals else None,
        logs_total=int(totals["logs"]) if totals else None,
    )


def parse_profile(lines: list[gemtext.Line]) -> Profile:
    sections = _sections(lines)
    name = icon = ""
    about, links, stats = [], [], None
    for title, sec in sections:
        if title.casefold() in ("actions", "logs"):
            continue
        if not name and title:
            icon, _, name = title.rpartition(" ")
            icon = icon.strip()
        for line in sec:
            if isinstance(line, Text) and line.text.strip():
                if m := PROFILE_STATS.search(line.text):
                    stats = m
                else:
                    about.append(line.text.strip())
            elif isinstance(line, Link):
                links.append(line.url)
    num = lambda k: int(stats[k]) if stats else None  # noqa: E731
    return Profile(
        name=name,
        icon=icon,
        about=about,
        followers=num("followers"),
        following=num("following"),
        logs=num("logs"),
        docked=stats["docked"].strip() if stats else "",
        links=links,
        actions=gemtext.links(_section(sections, "Actions")),
        posts=parse_posts(_section(sections, "Logs")),
        bio=_field(about, "👋"),
        location=_field(about, "🌍"),
    )


def _field(about: list[str], marker: str) -> str:
    for line in about:
        if line.startswith(marker):
            return line.removeprefix(marker).strip()
    return ""


class Station:
    def __init__(self, client: Client | None = None, base: str = BASE):
        self.client = client or Client()
        self.base = base

    def url(self, path: str) -> str:
        return urljoin(self.base, path)

    async def get(self, path: str) -> Response:
        """Fetch a page; 1x (input) is returned, other non-2x statuses raise."""
        resp = await self.client.request(self.url(path))
        if resp.category == 6:
            raise CertificateRequired(f"{resp.status} {resp.meta}")
        if resp.category not in (1, 2):
            raise StationError(f"{resp.url}: {resp.status} {resp.meta}")
        return resp

    async def page(self, path: str) -> list[gemtext.Line]:
        resp = await self.get(path)
        if resp.category == 1:
            raise StationError(f"{path} asks for input: {resp.meta}")
        return gemtext.parse(resp.text)

    # -- reading --------------------------------------------------------------

    async def front_page(self) -> FrontPage:
        """Latest posts, recent joins and Station's totals, in one request."""
        return parse_front_page(await self.page("/"))

    async def feed(self) -> list[Post]:
        """Latest activity on the front page."""
        return (await self.front_page()).posts

    async def profile(self, name: str) -> Profile:
        return parse_profile(await self.page(f"/{name.lstrip('/')}"))

    async def thread(self, path: str) -> Thread:
        path = "/" + path.removeprefix(self.base).lstrip("/")
        return parse_thread(await self.page(path), path)

    async def tinylog(self, name: str) -> list[Post]:
        """All of a user's posts with creation times (icons aren't included there)."""
        resp = await self.get(f"/{name.strip('/')}/tinylog")
        if resp.category != 2:
            raise StationError(f"{resp.url}: {resp.status} {resp.meta}")
        return parse_tinylog(resp.text, self.base)

    async def search(self, query: str) -> list[Post]:
        return parse_posts(await self.page("/search?" + quote(query, safe="")))

    # -- actions (need a client certificate) ----------------------------------

    async def actions(self, path: str = "/") -> list[Link]:
        """Links in the page's Actions section, or every link for the front page."""
        lines = await self.page(path)
        acts = gemtext.links(_section(_sections(lines), "Actions"))
        return acts or gemtext.links(lines)

    async def submit(self, url: str, text: str | None = None) -> Response:
        """Request url; if it prompts for input (1x), answer with text."""
        resp = await self.client.request(self.url(url))
        if resp.category == 1:
            if text is None:
                raise StationError(f"{resp.url} asks for input: {resp.meta}")
            resp = await self.client.request(with_query(resp.url, text))
        if resp.category == 6:
            raise CertificateRequired(f"{resp.status} {resp.meta}")
        if resp.category not in (2, 3):
            raise StationError(f"{resp.url}: {resp.status} {resp.meta}")
        return resp

    async def find_action(self, path: str, *keywords: str) -> Link:
        acts = await self.actions(path)
        for kw in keywords:
            for link in acts:
                # "follow" must not pick "Unfollow", nor "thumb" an "Unthumb".
                if re.search(rf"(?<!un){re.escape(kw)}", link.label, re.IGNORECASE):
                    return link
        have = ", ".join(link.label for link in acts) or "none"
        hint = (" (only 'Join Station': no client certificate, or it isn't a Station identity)"
                if any("join" in link.url for link in acts) else "")
        raise StationError(f"no {'/'.join(keywords)!r} action on {path}; available: {have}{hint}")

    async def act(self, path: str, *keywords: str, text: str | None = None) -> Response:
        link = await self.find_action(path, *keywords)
        return await self.submit(urljoin(self.url(path), link.url), text)

    async def write(self, text: str) -> Response:
        """Write a new log (post)."""
        return await self.act("/", "new log", "write", "new post", "log", text=text)

    async def reply(self, post_path: str, text: str) -> Response:
        return await self.act(post_path, "reply", text=text)

    async def thumb(self, post_path: str) -> Response:
        return await self.act(post_path, "thumb", "👍")

    async def follow(self, name: str) -> Response:
        return await self.act(f"/{name.lstrip('/')}", "follow")
