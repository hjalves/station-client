"""A small asyncio Gemini client: TOFU, scoped client certificates, redirects, retries."""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import os
import ssl
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urldefrag, urljoin, urlsplit, uses_netloc, uses_relative

from cryptography import x509

# Teach urllib that gemini:// URLs have a host and relative references.
for _lst in (uses_relative, uses_netloc):
    if "gemini" not in _lst:
        _lst.append("gemini")

DEFAULT_PORT = 1965
MAX_HEADER = 1024 + 5  # two digits, space, 1024-byte meta, CRLF


class GeminiError(Exception):
    """Transport or protocol failure (not a non-2x status, which is a normal Response)."""


class TofuError(GeminiError):
    """The server's certificate doesn't match the one remembered for that host."""


@dataclass
class Response:
    url: str
    status: int
    meta: str
    body: bytes = b""

    @property
    def category(self) -> int:
        return self.status // 10

    @property
    def ok(self) -> bool:
        return self.category == 2

    @property
    def mimetype(self) -> str:
        return self.meta.split(";")[0].strip().lower() if self.ok else ""

    @property
    def charset(self) -> str:
        for param in self.meta.split(";")[1:]:
            k, _, v = param.partition("=")
            if k.strip().lower() == "charset":
                return v.strip().strip('"') or "utf-8"
        return "utf-8"

    @property
    def text(self) -> str:
        return self.body.decode(self.charset, errors="replace")


def with_query(url: str, text: str) -> str:
    """Answer an input (1x) prompt: the text, percent-encoded, replaces the query."""
    base = urldefrag(url)[0].split("?", 1)[0]
    return f"{base}?{quote(text, safe='')}"


def fingerprint(der: bytes) -> str:
    return "sha256:" + hashlib.sha256(der).hexdigest()


class KnownHosts:
    """Trust-on-first-use store: host:port -> certificate fingerprint and expiry, as JSON."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        try:
            self.hosts: dict[str, dict] = json.loads(self.path.read_text())
        except FileNotFoundError:
            self.hosts = {}

    def check(self, hostport: str, der: bytes) -> None:
        fp = fingerprint(der)
        cert = x509.load_der_x509_certificate(der)
        expires = cert.not_valid_after_utc
        known = self.hosts.get(hostport)
        if known and known["fingerprint"] != fp:
            if dt.datetime.fromisoformat(known["expires"]) > dt.datetime.now(dt.UTC):
                raise TofuError(
                    f"certificate for {hostport} changed: remembered {known['fingerprint']}, "
                    f"got {fp}; remove the entry from {self.path} if this is expected"
                )
            known = None  # the remembered certificate expired: accept the new one
        if not known:
            self.hosts[hostport] = {"fingerprint": fp, "expires": expires.isoformat()}
            self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.hosts, indent=2, sort_keys=True) + "\n")
        os.replace(tmp, self.path)


def default_data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    return Path(base) / "station-client"


class Client:
    """Gemini client.

    cert/key: a client certificate (PEM), sent only to URLs that start with cert_scope,
    so an identity isn't leaked to every capsule you visit.
    known_hosts: path of the TOFU store; None turns certificate checking off.
    """

    def __init__(
        self,
        cert: str | Path | None = None,
        key: str | Path | None = None,
        cert_scope: str | None = None,
        known_hosts: str | Path | None = None,
        timeout: float = 30,
        retries: int = 2,
        max_redirects: int = 5,
    ):
        if cert and not cert_scope:
            raise ValueError("cert_scope is required with a client certificate")
        self.cert_scope = cert_scope
        self.timeout = timeout
        self.retries = retries
        self.max_redirects = max_redirects
        self.known_hosts = KnownHosts(known_hosts) if known_hosts else None
        self._anon_ctx = self._context()
        self._cert_ctx = self._context(cert, key) if cert else None

    @staticmethod
    def _context(cert=None, key=None) -> ssl.SSLContext:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.check_hostname = False  # Gemini uses self-signed certs: TOFU instead of CAs
        ctx.verify_mode = ssl.CERT_NONE
        if cert:
            ctx.load_cert_chain(cert, key)
        return ctx

    def _ctx_for(self, url: str) -> ssl.SSLContext:
        if self._cert_ctx and self.cert_scope and url.startswith(self.cert_scope):
            return self._cert_ctx
        return self._anon_ctx

    async def request(self, url: str, follow_redirects: bool = True) -> Response:
        url = urldefrag(url)[0]
        for _ in range(self.max_redirects + 1):
            resp = await self._request_once(url)
            if resp.category != 3 or not follow_redirects:
                return resp
            target = urljoin(url, resp.meta)
            if urlsplit(target).scheme != "gemini":
                return resp  # cross-protocol redirect: leave it to the caller
            url = target
        raise GeminiError(f"too many redirects (last: {url})")

    async def _request_once(self, url: str) -> Response:
        parts = urlsplit(url)
        if parts.scheme != "gemini" or not parts.hostname:
            raise GeminiError(f"not a gemini URL: {url}")
        if len(url.encode()) > 1024:
            raise GeminiError("URL longer than 1024 bytes")
        host, port = parts.hostname, parts.port or DEFAULT_PORT

        reader, writer = await self._connect(host, port, self._ctx_for(url))
        try:
            if self.known_hosts:
                der = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
                self.known_hosts.check(f"{host}:{port}", der)
            writer.write(f"{url}\r\n".encode())
            await writer.drain()
            async with asyncio.timeout(self.timeout):
                header = await reader.readuntil(b"\n")
                status, meta = _parse_header(header)
                body = await _read_body(reader) if status // 10 == 2 else b""
        except asyncio.IncompleteReadError as e:
            raise GeminiError(f"connection closed before a full header: {e.partial[:80]!r}")
        except asyncio.LimitOverrunError:
            raise GeminiError("response header too long")
        except TimeoutError:
            raise GeminiError(f"timed out reading from {host}:{port}")
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, ssl.SSLError):
                pass
        return Response(url, status, meta, body)

    async def _connect(self, host, port, ctx):
        delay = 1.0
        for attempt in range(self.retries + 1):
            try:
                async with asyncio.timeout(self.timeout):
                    return await asyncio.open_connection(
                        host, port, ssl=ctx, server_hostname=host, limit=MAX_HEADER + 1
                    )
            except (OSError, TimeoutError) as e:
                if attempt == self.retries:
                    raise GeminiError(f"cannot connect to {host}:{port}: {str(e) or 'timed out'}")
                await asyncio.sleep(delay)
                delay *= 2

    def fetch(self, url: str, follow_redirects: bool = True) -> Response:
        """Synchronous convenience wrapper around request()."""
        return asyncio.run(self.request(url, follow_redirects))


def _parse_header(line: bytes) -> tuple[int, str]:
    text = line.decode("utf-8", errors="replace").rstrip("\r\n")
    code, _, meta = text.partition(" ")
    if len(code) != 2 or not code.isdigit():
        raise GeminiError(f"malformed response header: {text[:80]!r}")
    return int(code), meta.strip()


async def _read_body(reader: asyncio.StreamReader) -> bytes:
    chunks = []
    try:
        while chunk := await reader.read(65536):
            chunks.append(chunk)
    except (ssl.SSLError, ConnectionResetError):
        pass  # many servers close without close_notify after the body; keep what arrived
    return b"".join(chunks)
