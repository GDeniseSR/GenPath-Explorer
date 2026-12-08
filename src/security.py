"""Request origin checks and security response headers (plain ASGI, SSE-safe)."""

import json
import logging
import os
import re
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

DEFAULT_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

_HOST_RE = re.compile(
    r"^(?:(\[::1\])|([a-z0-9.-]+))(?::(\d{1,5}))?$",
    re.IGNORECASE,
)

_ORIGIN_RE = re.compile(
    r"^(https?)://(?:(\[::1\])|([a-z0-9.-]+))(?::(\d{1,5}))?$",
    re.IGNORECASE,
)

STATIC_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-frame-options", b"DENY"),
    (
        b"content-security-policy",
        b"frame-ancestors 'none'; base-uri 'self'; object-src 'none'",
    ),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"cross-origin-opener-policy", b"same-origin"),
)


def allowed_hosts_from_env() -> frozenset[str]:
    """Loopback hosts plus any comma-separated hosts in GENPATH_ALLOWED_HOSTS."""

    extra = os.environ.get("GENPATH_ALLOWED_HOSTS", "")
    hosts = set(DEFAULT_ALLOWED_HOSTS)
    for item in extra.split(","):
        host = item.strip().lower()
        if host and host != "*" and not host.endswith("."):
            hosts.add(host)
    return frozenset(hosts)


def _collect_headers(scope: Scope) -> dict[bytes, list[str]]:
    collected: dict[bytes, list[str]] = {}
    for name, value in scope.get("headers", ()):
        collected.setdefault(name.lower(), []).append(value.decode("latin-1"))
    return collected


def _parse_host(raw: str, allowed_hosts: frozenset[str]) -> tuple[str, int | None] | None:
    match = _HOST_RE.match(raw.strip())
    if not match:
        return None

    hostname = "::1" if match.group(1) else match.group(2).lower()
    if hostname.endswith(".") or hostname not in allowed_hosts:
        return None

    port = int(match.group(3)) if match.group(3) else None
    if port is not None and not (1 <= port <= 65535):
        return None

    return hostname, port


def _parse_origin(raw: str) -> tuple[str, str, int | None] | None:
    value = raw.strip()
    if not value or value.lower() == "null":
        return None

    match = _ORIGIN_RE.match(value)
    if not match:
        return None

    scheme = match.group(1).lower()
    hostname = "::1" if match.group(2) else match.group(3).lower()
    port = int(match.group(4)) if match.group(4) else None
    if port is not None and not (1 <= port <= 65535):
        return None

    return scheme, hostname, port


def _matches_host(
    scheme: str,
    target_host: str,
    target_port: int | None,
    host_name: str,
    host_port: int | None,
) -> bool:
    if target_host != host_name:
        return False

    default_port = 80 if scheme == "http" else 443
    if host_port is None:
        return target_port is None or target_port == default_port
    return (target_port or default_port) == host_port


def _referer_matches_host(raw: str, host_name: str, host_port: int | None) -> bool:
    try:
        parsed = urlsplit(raw.strip())
        ref_port = parsed.port
    except ValueError:
        return False

    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.hostname:
        return False

    return _matches_host(scheme, parsed.hostname.lower(), ref_port, host_name, host_port)


class SecurityMiddleware:
    """Blocks cross-site / DNS-rebinding requests and adds security headers."""

    def __init__(self, app: ASGIApp, allowed_hosts: frozenset[str] | None = None):
        self.app = app
        self.allowed_hosts = allowed_hosts if allowed_hosts is not None else DEFAULT_ALLOWED_HOSTS

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        path = scope.get("path", "")
        headers = _collect_headers(scope)

        reason = self._check_request(method, path, headers)
        if reason is not None:
            logger.warning("Blocked %s %s: %s", method, path, reason)
            await self._send_forbidden(send, method)
            return

        async def send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                out_headers = list(message.get("headers", []))
                existing = {name.lower() for name, _ in out_headers}

                for name, value in STATIC_SECURITY_HEADERS:
                    if name not in existing:
                        out_headers.append((name, value))

                if path.startswith("/api"):
                    out_headers = [
                        (name, value)
                        for name, value in out_headers
                        if name.lower() != b"cache-control"
                    ]
                    out_headers.append((b"cache-control", b"no-store"))
                elif b"cache-control" not in existing:
                    out_headers.append((b"cache-control", b"no-store"))

                message = {**message, "headers": out_headers}

            await send(message)

        await self.app(scope, receive, send_with_security_headers)

    def _check_request(
        self, method: str, path: str, headers: dict[bytes, list[str]]
    ) -> str | None:
        host_values = headers.get(b"host", [])
        if len(host_values) != 1:
            return "missing or duplicate Host header"

        parsed_host = _parse_host(host_values[0], self.allowed_hosts)
        if parsed_host is None:
            return f"disallowed Host {host_values[0]!r}"
        host_name, host_port = parsed_host

        origin_values = headers.get(b"origin", [])
        if len(origin_values) > 1:
            return "duplicate Origin header"
        if origin_values:
            parsed_origin = _parse_origin(origin_values[0])
            if parsed_origin is None:
                return f"invalid Origin {origin_values[0]!r}"
            scheme, origin_host, origin_port = parsed_origin
            if not _matches_host(scheme, origin_host, origin_port, host_name, host_port):
                return f"Origin {origin_values[0]!r} does not match Host {host_values[0]!r}"

        fetch_site_values = headers.get(b"sec-fetch-site", [])
        if len(fetch_site_values) > 1:
            return "duplicate Sec-Fetch-Site header"
        if fetch_site_values:
            site = fetch_site_values[0].strip().lower()
            if site not in ("same-origin", "none"):
                # Allow top-level link clicks to the SPA page, but never to /api or iframes.
                mode = (headers.get(b"sec-fetch-mode", [""])[0]).strip().lower()
                dest = (headers.get(b"sec-fetch-dest", [""])[0]).strip().lower()
                is_top_level_page_nav = (
                    site == "cross-site"
                    and method in ("GET", "HEAD")
                    and not path.startswith("/api")
                    and not origin_values
                    and mode == "navigate"
                    and dest == "document"
                )
                if not is_top_level_page_nav:
                    return f"disallowed Sec-Fetch-Site {site!r}"
        elif not origin_values:
            # Older browsers without Sec-Fetch-Site: check Referer if present.
            referer_values = headers.get(b"referer", [])
            if len(referer_values) > 1:
                return "duplicate Referer header"
            if referer_values and not _referer_matches_host(
                referer_values[0], host_name, host_port
            ):
                return f"Referer {referer_values[0]!r} does not match Host {host_values[0]!r}"

        return None

    @staticmethod
    async def _send_forbidden(send: Send, method: str) -> None:
        body = b"" if method == "HEAD" else json.dumps({"detail": "Forbidden"}).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"cache-control", b"no-store"),
            *STATIC_SECURITY_HEADERS,
        ]
        await send({"type": "http.response.start", "status": 403, "headers": headers})
        await send({"type": "http.response.body", "body": body})
