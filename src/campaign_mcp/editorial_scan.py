"""Opt-in local reader for public pages. Never registered as an MCP network tool."""

import http.client
import ipaddress
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

AGENT = "DistributionFactory"
MAX_BODY = 4_000_000


def _address(host):
    records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ips = [ipaddress.ip_address(row[4][0]) for row in records]
    if not ips or any(
        not ip.is_global or ip.is_multicast or getattr(ip, "ipv4_mapped", None)
        for ip in ips
    ):
        raise ValueError("Not a public address")
    return str(next((ip for ip in ips if ip.version == 4), ips[0]))


class _PublicHTTPS(http.client.HTTPSConnection):
    def connect(self):
        # Resolve once per request, pin the destination and retain TLS hostname validation.
        raw = socket.create_connection((_address(self.host), 443), timeout=self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def _get(url, robots=False, *, redirects=False, timeout=10):
    target = urlsplit(url)
    if (
        target.scheme != "https"
        or not target.hostname
        or target.port not in (None, 443)
        or target.username is not None
        or target.password is not None
        or target.fragment
    ):
        raise ValueError("Use plain public HTTPS URLs")
    conn = _PublicHTTPS(
        target.hostname, timeout=timeout, context=ssl.create_default_context()
    )
    try:
        path = (target.path or "/") + ("?" + target.query if target.query else "")
        conn.request(
            "GET",
            path,
            headers={"User-Agent": AGENT + "/1.0", "Accept-Encoding": "identity"},
        )
        with conn.getresponse() as r:
            if redirects and r.status in (301, 302, 303, 307, 308):
                return r.status, r.getheader("Location", "")
            if r.status != 200:
                return r.status, ""
            if not robots and r.headers.get_content_type() not in (
                "text/html",
                "application/xhtml+xml",
            ):
                raise ValueError("Not HTML")
            if r.getheader("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("Unsupported encoding")
            body = r.read(MAX_BODY + 1)
            if len(body) > MAX_BODY:
                raise ValueError("Page too large")
            return r.status, body.decode(
                r.headers.get_content_charset() or "utf-8", errors="replace"
            )
    finally:
        conn.close()


class Reader:
    def __init__(self, host):
        self.host = host
        self.delay = 1.0
        self.last = 0
        self.robots = RobotFileParser()
        self.stop = None
        try:
            code, text = _get("https://" + host + "/robots.txt", robots=True)
            if code not in (200, 404, 410) or text.lstrip().startswith("<"):
                self.stop = "robots unavailable"
                return
            self.robots.parse(text.splitlines())
            rate = self.robots.request_rate(AGENT)
            self.delay = max(
                1,
                self.robots.crawl_delay(AGENT) or 0,
                rate.seconds / max(rate.requests, 1) if rate else 0,
            )
            if self.delay > 30:
                self.stop = "manual review of crawl interval"
        except (OSError, ValueError, LookupError, http.client.HTTPException):
            self.stop = "robots unavailable"

    def read(self, url):
        if self.stop:
            return "", self.stop
        if urlsplit(url).hostname != self.host or not self.robots.can_fetch(AGENT, url):
            return "", "not allowed for this reader"
        sleep(max(0, self.last + self.delay - monotonic()))
        try:
            code, body = _get(url)
            if code in (401, 403, 429):
                self.stop = f"HTTP {code}"
            return body, f"HTTP {code}"
        except (OSError, ValueError, LookupError, http.client.HTTPException):
            return "", "unavailable or invalid response"
        finally:
            self.last = monotonic()


def collect(urls, policies=True):
    from .editorial_pages import parse

    def scan_host(group):
        reader = Reader(urlsplit(group[0]).hostname)
        cached = {}
        for url in group:
            body, status = reader.read(url)
            item = {"source": url, "html": body, "status": status}
            if body and policies:
                routes = parse(url, body)["routes"]
                # Prefer contributor terms over a generic About or advertising page.
                routes.sort(key=lambda r: "write-for-us" not in (r.get("url") or ""))
                for route in routes:
                    target = route.get("url")
                    if (
                        route["kind"] != "policy"
                        or not target
                        or urlsplit(target).hostname != reader.host
                        or urlsplit(target).query
                        or target == url
                    ):
                        continue
                    if target not in cached:
                        cached[target] = reader.read(target)
                    item.update(
                        policy_url=target,
                        policy_html=cached[target][0],
                        policy_status=cached[target][1],
                    )
                    break
            yield item

    groups = {}
    for url in urls:
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.port not in (None, 443)
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.fragment
        ):
            yield {
                "source": url,
                "status": "Not a public HTTPS article URL",
                "html": "",
            }
            continue
        groups.setdefault(parts.hostname, []).append(url)
    with ThreadPoolExecutor(max_workers=4) as pool:
        # Bound retained HTML even if a single publisher has many articles.
        readers = [scan_host(group) for group in groups.values()]
        while readers:
            active = []
            for start in range(0, len(readers), 4):
                batch = readers[start : start + 4]
                for reader, result in zip(
                    batch, pool.map(lambda it: next(it, None), batch), strict=True
                ):
                    if result is not None:
                        active.append(reader)
                        yield result
            readers = active
