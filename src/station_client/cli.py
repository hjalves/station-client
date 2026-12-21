"""station: command-line client for gemini://station.martinrue.com/"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sys
import textwrap
from pathlib import Path

from gemkit import Client, GeminiError, identity

from .station import BASE, Post, Station


def default_data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    return Path(base) / "station-client"


def _width() -> int:
    return min(shutil.get_terminal_size((88, 20)).columns, 100) - 4


def _wrap(text: str, indent: str = "  ") -> str:
    out = []
    for para in text.splitlines():
        out.append(textwrap.fill(para, _width(), initial_indent=indent,
                                 subsequent_indent=indent) if para.strip() else "")
    return "\n".join(out)


def _show_post(p: Post) -> None:
    if p.in_reply_to:
        stats = f"reply in {p.in_reply_to}'s post"
    else:
        stats = f"💬 {p.replies} · 👍 {p.thumbs}"
    when = f"{p.created:%Y-%m-%d %H:%M} UTC" if p.created else p.age or ""
    print(f"{p.icon} {p.author} · {when} · {stats}".lstrip().replace(" ·  ·", " ·"))
    print(_wrap(p.text))
    print(f"  → {p.path}\n")


def _identity_paths(args) -> tuple[Path | None, Path | None]:
    cert = args.cert or os.environ.get("STATION_CERT")
    key = args.key or os.environ.get("STATION_KEY")
    if cert:
        return Path(cert).expanduser(), Path(key).expanduser() if key else None
    d = default_data_dir() / "identity"
    if (d / "cert.pem").exists():
        return d / "cert.pem", d / "key.pem"
    return None, None


def _text(arg: str) -> str:
    text = sys.stdin.read() if arg == "-" else arg
    if not text.strip():
        raise SystemExit("empty text")
    return text.strip()


async def run(args) -> int:
    cert, key = _identity_paths(args)
    if args.anonymous:
        cert = key = None
    client = Client(cert=cert, key=key, cert_scope=BASE if cert else None,
                    known_hosts=default_data_dir() / "known_hosts.json")
    st = Station(client)
    cmd = args.cmd

    if cmd == "feed":
        for p in await st.feed():
            _show_post(p)
    elif cmd == "user":
        pr = await st.profile(args.name)
        print(f"{pr.icon} {pr.name}")
        for line in pr.about:
            print(f"  {line}")
        print(f"  Followers {pr.followers} · Following {pr.following} · Logs {pr.logs}"
              f" · Docked {pr.docked}")
        for link in pr.links:
            print(f"  🔗 {link}")
        print()
        for p in pr.posts:
            _show_post(p)
    elif cmd == "read":
        t = await st.thread(args.path)
        p = t.post
        print(f"{p.icon} {p.author} · {p.age}")
        print(_wrap(p.text))
        for link in t.links:
            print(f"  🔗 {link}")
        if p.thumbed_by:
            print(f"  👍 {', '.join(p.thumbed_by)}")
        print(f"\n💬 {len(t.replies)} replies (newest first)\n")
        for r in t.replies:
            print(f"{r.icon} {r.author} · {r.age}")
            print(_wrap(r.text) + "\n")
    elif cmd == "tinylog":
        for p in await st.tinylog(args.name):
            _show_post(p)
    elif cmd == "search":
        for p in await st.search(args.query):
            _show_post(p)
    elif cmd == "get":
        resp = await st.get(args.path)
        if resp.category != 2:
            print(f"{resp.status} {resp.meta}")
        sys.stdout.write(resp.text)
    elif cmd == "actions":
        for link in await st.actions(args.path):
            print(f"{link.label}\t{link.url}")
    elif cmd == "act":
        resp = await st.act(args.path, args.label,
                            text=_text(args.text) if args.text is not None else None)
        print(f"{resp.status} {resp.meta}")
    elif cmd == "post":
        print(f"{(r := await st.write(_text(args.text))).status} {r.meta}")
    elif cmd == "reply":
        print(f"{(r := await st.reply(args.path, _text(args.text))).status} {r.meta}")
    elif cmd == "thumb":
        print(f"{(r := await st.thumb(args.path)).status} {r.meta}")
    elif cmd == "follow":
        print(f"{(r := await st.follow(args.name)).status} {r.meta}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="station", description=__doc__)
    ap.add_argument("--cert", help="client certificate PEM (env STATION_CERT; default: "
                    f"{default_data_dir() / 'identity/cert.pem'})")
    ap.add_argument("--key", help="its private key PEM (env STATION_KEY; omit if in --cert)")
    ap.add_argument("-a", "--anonymous", action="store_true", help="don't send a certificate")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("feed", help="latest activity on the front page")
    sub.add_parser("user", help="a capsuleer's profile and logs").add_argument("name")
    sub.add_parser("read", help="a post and its replies").add_argument(
        "path", help="e.g. /dk/f074014f834242339ed5c6c32b9ca502 or its full URL")
    sub.add_parser("tinylog", help="all of a user's logs, with timestamps").add_argument("name")
    sub.add_parser("search", help="search logs and replies").add_argument("query")
    sub.add_parser("get", help="print a page's raw gemtext").add_argument("path")
    sub.add_parser("actions", help="action links on a page").add_argument(
        "path", nargs="?", default="/")
    p = sub.add_parser("act", help="follow an action link by label, answering its prompt")
    p.add_argument("path")
    p.add_argument("label", help="part of the action's label, e.g. 'reply'")
    p.add_argument("text", nargs="?", help="input to send if it asks ('-' = stdin)")
    sub.add_parser("post", help="write a new log").add_argument("text", help="'-' = stdin")
    p = sub.add_parser("reply", help="reply to a post")
    p.add_argument("path")
    p.add_argument("text", help="'-' = stdin")
    sub.add_parser("thumb", help="give a post a thumb").add_argument("path")
    sub.add_parser("follow", help="follow a capsuleer").add_argument("name")
    p = sub.add_parser("gencert", help="create a new client certificate (identity)")
    p.add_argument("name", help="certificate common name")
    sub.add_parser("whoami", help="show the client certificate in use")

    args = ap.parse_args(argv)
    if args.cmd in ("gencert", "whoami"):
        cert, key = _identity_paths(args)
        if args.cmd == "whoami":
            if not cert:
                raise SystemExit("no client certificate configured")
            print(f"cert: {cert}\n{identity.describe(cert)}")
            return 0
        d = default_data_dir() / "identity"
        cert, key = (cert, key) if args.cert else (d / "cert.pem", d / "key.pem")
        fp = identity.generate(args.name, cert, key or cert.with_name("key.pem"))
        print(f"wrote {cert}\n{fp}")
        return 0
    try:
        return asyncio.run(run(args))
    except GeminiError as e:
        print(f"station: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:  # e.g. piped into head
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
