from pathlib import Path

from station_client import gemtext
from station_client.gemtext import Heading, Link, ListItem, Preformatted, Quote, Text
from station_client.station import parse_front_page, parse_posts, parse_profile, parse_thread

FIX = Path(__file__).parent / "fixtures"


def lines(name):
    return gemtext.parse((FIX / f"{name}.gmi").read_text())


def test_gemtext_line_types():
    src = "# T\n=> gemini://x/ X y\n=>\t/a\tB\n* item\n> q\n```alt\n=> not a link\n```\nplain\n#### four"
    assert gemtext.parse(src) == [
        Heading(1, "T"), Link("gemini://x/", "X y"), Link("/a", "B"), ListItem("item"),
        Quote("q"), Preformatted("alt", ["=> not a link"]), Text("plain"), Text("#### four"),
    ]


def test_feed():
    posts = parse_posts(lines("home"))
    assert len(posts) >= 30
    p = posts[0]
    assert (p.author, p.icon, p.replies, p.thumbs, p.age) == ("dk", "☄️", 2, 0, "2 hours ago")
    assert p.path == "/dk/f074014f834242339ed5c6c32b9ca502"
    assert p.text.startswith("Hi all!") and p.text.endswith("Any tips or suggestions appreciated!")
    assert all(p.path.startswith(f"/{p.author}/") for p in posts)


def test_thread():
    t = parse_thread(lines("post"), "/davep/dcc1691f1ac34c05acb45282e242d263")
    assert t.post.author == "davep" and t.post.age == "1 day ago"
    assert t.post.text.startswith("Back in September") and t.post.text.endswith("Bizarre.")
    assert "\n\n" in t.post.text  # paragraphs kept
    assert t.post.thumbed_by == ["gritty", "knusper", "wgx", "greenaxol35", "darquill", "dk"]
    assert [a.label for a in t.actions] == ["👋 Join Station"]
    assert len(t.replies) == 6
    assert (t.replies[0].author, t.replies[0].age) == ("tauon", "12 hours ago")
    assert t.replies[0].text == "@gorf I prefer slackware over slack"


def test_profile():
    pr = parse_profile(lines("user"))
    assert (pr.name, pr.icon, pr.followers, pr.following, pr.logs) == ("dk", "☄️", 2, 3, 7)
    assert pr.docked == "4 years ago"
    assert pr.about == ["👋 SW Developer", "🌍 Portugal 🇵🇹"]
    assert (pr.bio, pr.location, pr.link) == ("SW Developer", "Portugal 🇵🇹",
                                              "gemini://gemini.hjalves.dev")
    assert pr.links == ["gemini://gemini.hjalves.dev"]
    assert len(pr.posts) == 7 and pr.posts[-1].text == "This is very cool"


def test_search_marks_replies():
    posts = parse_posts(lines("search"))
    assert posts[0].author == "scottnm" and posts[0].in_reply_to == "dk"
    assert posts[0].replies is None
    assert posts[1].author == "dk" and posts[1].in_reply_to is None


def test_tinylog():
    import datetime as dt
    from station_client.station import parse_tinylog

    posts = parse_tinylog((FIX / "tinylog.gmi").read_text())
    assert len(posts) == 7
    p = posts[0]
    assert p.author == "dk" and p.path == "/dk/f074014f834242339ed5c6c32b9ca502"
    assert p.created == dt.datetime(2026, 12, 10, 16, 20, tzinfo=dt.UTC)
    assert (p.replies, p.thumbs) == (2, 0)
    assert p.text == ("Hi all! I’m hosting a capsule with a Kagi News client: "
                      "gemini://news.hjalves.dev/\nAny tips or suggestions appreciated!")
    assert posts[-1].text == "This is very cool"
    # Same posts as the profile page, in the same order.
    assert [q.path for q in posts] == [q.path for q in parse_profile(lines("user")).posts]


def test_tinylog_keeps_markup_like_text():
    from station_client.station import parse_tinylog

    src = ("# u on Station\nauthor: u\n\n## 2026-01-02 03:04 UTC\n> quoted\n=> gemini://x/ not stats\n"
           "## not a date\n\n=> gemini://station.martinrue.com/u/0123456789abcdef0123456789abcdef"
           " · 1 Reply · 1 Thumb\n")
    (p,) = parse_tinylog(src)
    assert p.text == "> quoted\n=> gemini://x/ not stats\n## not a date"
    assert (p.replies, p.thumbs) == (1, 1)


def test_profile_without_location_or_link():
    src = ("### 🛸 reala\n\n👋 newbie to gemini\n\n"
           "🗣 Followers 0 · Following 0 · Logs 1 · Docked 2 days ago\n\n"
           "### Actions\n=>/join 👋 Join Station\n### Logs\n")
    pr = parse_profile(gemtext.parse(src))
    assert (pr.name, pr.bio, pr.location, pr.link) == ("reala", "newbie to gemini", "", "")
    assert pr.docked == "2 days ago"


def test_front_page():
    fp = parse_front_page(lines("home"))
    assert fp.posts == parse_posts(lines("home"))
    assert (fp.docked_total, fp.logs_total) == (2476, 10015)
    assert fp.docked[0].name == "thoma" and fp.docked[0].age == "16 hours ago"
    assert "jkossen" in [d.name for d in fp.docked] and len(fp.docked) >= 10
