"""Requests of the source scripts, and the rules for where they may go.

A script may reach websites on the internet. Computers in the user's own network, or this one, only when the
extension is made for that server (its address, or an address the user entered in its settings), as in TempestPlayer.
Names are looked up, so a public name that points into the own network counts as private too.
"""

from __future__ import annotations

import gzip
import http.cookiejar
import ipaddress
import logging
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from tempestread.core.errors import AppError

log = logging.getLogger(__name__)
TIMEOUT = 30
LARGEST_ANSWER = 32_000_000
MOST_REDIRECTS = 8
METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD")
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")


def is_private_name(host: str) -> bool:
    """A computer in the own network or this one, by its written form (no lookup)."""
    name = host.lower().strip("[]")
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return name.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")) or name == "localhost" or "." not in name
    return _private(address)


def _private(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return not address.is_global or address.is_private or address.is_multicast


def resolves_private(host: str) -> bool:
    """True if any address the name stands for is private. A name that cannot be looked up is not reachable anyway."""
    try:
        found = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        return False
    for *_, sockaddr in found:
        try:
            if _private(ipaddress.ip_address(sockaddr[0].split("%")[0])):
                return True
        except ValueError:
            return True
    return False


@dataclass
class Rules:
    """Where one extension may go: the internet, and private hosts it is made for."""
    own_hosts: set[str] = field(default_factory=set)

    @classmethod
    def for_source(cls, base_url: str, options: Iterable[Any] = ()) -> Rules:
        hosts = set()
        for value in [base_url, *options]:
            if isinstance(value, str) and value.startswith(("http://", "https://")):
                host = urllib.parse.urlsplit(value).hostname
                if host:
                    hosts.add(host.lower())
        return cls(hosts)

    def check(self, url: str) -> str:
        """The address, or AppError if it may not be reached."""
        parts = urllib.parse.urlsplit(url.strip())
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or not host:
            raise AppError(f"This address is not allowed: {_shown(url)}")
        if host in self.own_hosts:
            return url.strip()
        if is_private_name(host) or resolves_private(host):
            raise AppError(f"This address is not allowed: {_shown(url)}")
        return url.strip()


def whole_address(url: str) -> str:
    """Spaces and other characters a browser would encode, encoded (extensions often put search text in as it is)."""
    return urllib.parse.quote(url.strip(), safe=":/?#[]@!$&'()*+,;=%~|^{}`")


def _shown(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((parts.scheme, parts.hostname or "", parts.path, "", ""))[:200]


class _Redirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, rules: Rules, follow: bool) -> None:
        self.rules = rules
        self.follow = follow

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201 (urllib's signature)
        if not self.follow:
            return None
        self.rules.check(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _Answer(Exception):
    """An HTTP error is an answer too; urllib raises it."""


def decode(body: bytes, content_type: str) -> str:
    """Text as the server declares it, as UTF-8 if it is that, or else one character per byte (as TempestPlayer)."""
    match = re.search(r"charset\s*=\s*\"?([^\";,\s]+)", content_type, re.I)
    if match:
        try:
            return body.decode(match.group(1), errors="replace")
        except LookupError:
            pass
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        if re.search(r"^\s*text/|json|xml|javascript|mpegurl", content_type, re.I):
            return body.decode("utf-8", errors="replace")
        return body.decode("latin-1")


def _unpack(body: bytes, encoding: str) -> bytes:
    encoding = encoding.lower().strip()
    if encoding == "gzip":
        return gzip.decompress(body)
    if encoding == "deflate":
        try:
            return zlib.decompress(body)
        except zlib.error:
            return zlib.decompress(body, -zlib.MAX_WBITS)
    return body


class Fetcher:
    """Sends requests for one extension, with its own cookies."""

    def __init__(self, rules: Rules) -> None:
        self.rules = rules
        self.cookies = http.cookiejar.CookieJar()

    def raw(self, method: str, url: str, headers: dict[str, str] | None = None, body: bytes | None = None,
            follow: bool = True, largest: int = LARGEST_ANSWER) -> tuple[int, str, dict[str, str], bytes, str]:
        """status, reason, headers (lower case), body, final address."""
        method = method.upper()
        if method not in METHODS:
            raise AppError("Unsupported request")
        url = self.rules.check(whole_address(url))
        request = urllib.request.Request(url, data=body, method=method)
        given = {str(k): str(v) for k, v in (headers or {}).items() if v is not None}
        for name, value in given.items():
            if name.lower() in ("accept-encoding", "host", "content-length", "connection"):
                continue  # urllib sets them; only gzip and deflate can be unpacked here
            request.add_header(name, value)
        if not any(name.lower() == "user-agent" for name in given):
            request.add_header("User-Agent", USER_AGENT)
        request.add_header("Accept-Encoding", "gzip, deflate")
        opener = urllib.request.build_opener(_Redirects(self.rules, follow), urllib.request.HTTPCookieProcessor(self.cookies))
        try:
            reply = opener.open(request, timeout=TIMEOUT)
        except urllib.error.HTTPError as answer:
            reply = answer  # an error page is an answer, too
        except AppError:
            raise
        except (urllib.error.URLError, OSError, ValueError) as problem:
            reason = getattr(problem, "reason", problem)
            raise AppError(f"The request failed: {reason}") from None
        try:
            data = reply.read(largest + 1)
            if len(data) > largest:
                raise AppError("The answer is too large")
            found = {k.lower(): v for k, v in reply.headers.items()}
            data = _unpack(data, found.get("content-encoding", ""))
            return reply.status, getattr(reply, "reason", "") or "", found, data, reply.geturl()
        except (OSError, EOFError, zlib.error) as problem:
            raise AppError(f"The answer could not be read ({problem})") from None
        finally:
            reply.close()

    def request(self, method: str, url: str, headers: dict[str, str] | None, body: Any, follow: bool) -> dict[str, Any]:
        """The request of a script, answered in the shape of Mangayomi's Response."""
        if isinstance(body, list):
            content = bytes(int(b) & 0xFF for b in body)
        elif isinstance(body, str):
            content = body.encode("utf-8")
        elif body is None:
            content = None
        else:
            raise AppError("Unsupported request body")
        status, reason, found, data, final = self.raw(method, url, headers, content, follow)
        return {"body": decode(data, found.get("content-type", "")), "headers": found, "statusCode": status,
                "reasonPhrase": reason, "isRedirect": 300 <= status < 400,
                "request": {"method": method.upper(), "url": final, "headers": headers or {}, "followRedirects": follow}}
