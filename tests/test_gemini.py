import asyncio
import json
import ssl
from urllib.parse import unquote, urlsplit

import pytest

from station_client import identity
from station_client.gemini import Client, GeminiError, TofuError, with_query


async def handle(reader, writer):
    url = (await reader.readline()).decode().strip()
    u = urlsplit(url)
    peer = writer.get_extra_info("peercert")
    who = dict(x[0] for x in peer["subject"])["commonName"] if peer else "anon"
    routes = {
        "/hello": b"20 text/gemini; charset=utf-8\r\n# Hi \xe2\x98\x84\n",
        "/redir": b"31 /hello\r\n",
        "/loop": b"30 /loop\r\n",
        "/whoami": f"20 text/plain\r\n{who}".encode(),
        "/bad": b"garbage\r\n",
        "/ask": (f"20 text/plain\r\n{unquote(u.query)}" if u.query else "10 Say something\r\n").encode(),
    }
    if u.path == "/noclose":
        writer.write(b"20 text/plain\r\nbody without close_notify")
        await writer.drain()
        writer.transport.abort()
        return
    writer.write(routes.get(u.path, b"51 Not found\r\n"))
    await writer.drain()
    writer.close()


@pytest.fixture
def certs(tmp_path):
    identity.generate("localhost", tmp_path / "srv.pem", tmp_path / "srv.key")
    identity.generate("alice", tmp_path / "alice.pem", tmp_path / "alice.key")
    return tmp_path


@pytest.fixture
def server(certs):
    """Run a TLS Gemini server in a background loop; yields its base URL."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certs / "srv.pem", certs / "srv.key")
    ctx.verify_mode = ssl.CERT_OPTIONAL
    ctx.load_verify_locations(certs / "alice.pem")  # accept the self-signed test identity
    loop = asyncio.new_event_loop()
    srv = loop.run_until_complete(asyncio.start_server(handle, "127.0.0.1", 0, ssl=ctx))
    import threading
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    yield f"gemini://localhost:{srv.sockets[0].getsockname()[1]}"
    loop.call_soon_threadsafe(loop.stop)


def test_fetch_and_charset(server):
    r = Client().fetch(server + "/hello")
    assert (r.status, r.mimetype, r.text) == (20, "text/gemini", "# Hi ☄\n")


def test_redirect(server):
    r = Client().fetch(server + "/redir")
    assert r.url == server + "/hello" and r.ok
    assert Client().fetch(server + "/redir", follow_redirects=False).status == 31
    with pytest.raises(GeminiError, match="too many redirects"):
        Client().fetch(server + "/loop")


def test_input(server):
    r = Client().fetch(server + "/ask")
    assert (r.status, r.meta) == (10, "Say something")
    r = Client().fetch(with_query(r.url, "olá & bye?"))
    assert r.text == "olá & bye?"


def test_body_without_close_notify(server):
    assert Client().fetch(server + "/noclose").text == "body without close_notify"


def test_errors(server):
    assert Client().fetch(server + "/nope").status == 51
    with pytest.raises(GeminiError, match="malformed"):
        Client().fetch(server + "/bad")
    with pytest.raises(GeminiError, match="cannot connect"):
        Client(retries=0, timeout=2).fetch("gemini://127.0.0.1:1/")


def test_client_cert_is_scoped(server, certs):
    kw = dict(cert=certs / "alice.pem", key=certs / "alice.key")
    assert Client(cert_scope=server + "/", **kw).fetch(server + "/whoami").text == "alice"
    other = Client(cert_scope="gemini://elsewhere/", **kw)
    assert other.fetch(server + "/whoami").text == "anon"
    with pytest.raises(ValueError):
        Client(**kw)


def test_tofu(server, tmp_path):
    kh = tmp_path / "known.json"
    Client(known_hosts=kh).fetch(server + "/hello")
    (entry,) = json.loads(kh.read_text()).values()
    assert entry["fingerprint"].startswith("sha256:")
    Client(known_hosts=kh).fetch(server + "/hello")  # same cert: fine
    data = json.loads(kh.read_text())
    for v in data.values():
        v["fingerprint"] = "sha256:00"
    kh.write_text(json.dumps(data))
    with pytest.raises(TofuError):
        Client(known_hosts=kh).fetch(server + "/hello")
    for v in data.values():  # remembered cert expired: the new one is accepted
        v["expires"] = "2000-01-01T00:00:00+00:00"
    kh.write_text(json.dumps(data))
    Client(known_hosts=kh).fetch(server + "/hello")
