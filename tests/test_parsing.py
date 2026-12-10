from pathlib import Path

from station_client import gemtext
from station_client.gemtext import Heading, Link, ListItem, Preformatted, Quote, Text
from station_client.station import parse_posts, parse_profile, parse_thread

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
    assert pr.links == ["gemini://gemini.hjalves.dev"]
    assert len(pr.posts) == 7 and pr.posts[-1].text == "This is very cool"


def test_search_marks_replies():
    posts = parse_posts(lines("search"))
    assert posts[0].author == "scottnm" and posts[0].in_reply_to == "dk"
    assert posts[0].replies is None
    assert posts[1].author == "dk" and posts[1].in_reply_to is None
