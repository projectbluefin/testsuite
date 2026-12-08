#!/usr/bin/env python3
"""Deterministic HTTPS price fixtures for the SJC Gold and Stock Market add-ons (#1495).

The two price widgets fetch quotes from fixed public HTTPS endpoints: SJC Gold's
helper through ``curl_cffi``, Stock Market's helper through ``/usr/bin/curl``.
A CI oracle must not depend on live financial quotes, and the candidate must
not be patched, so the disposable guest answers those exact hostnames itself:

* ``scripts/stage_price_fixtures.py`` (runner host, before boot) generates a
  per-run test CA, signs a server certificate for :data:`FIXTURE_HOSTS`, adds
  the CA to the guest's system trust anchors, points the hostnames at loopback
  in ``/etc/hosts`` and installs this file plus the scenario catalog and a
  systemd unit under ``/etc/hive-price-fixtures``.
* The unit runs ``serve``: one HTTPS listener on ``127.0.0.1:443`` that answers
  provider requests from the selected catalog scenario, records every request,
  and takes scenario selection on the control host :data:`CONTROL_HOST`.
* ``probe`` runs in the guest as the desktop user before any scenario and proves
  that name resolution, ``/usr/bin/curl``, Python's default TLS context and
  (when installed) ``curl_cffi`` all reach this server through the system trust
  store, without ``-k`` or an explicit CA path.

Control API (HTTPS on :data:`CONTROL_HOST`, loopback only):

``GET /health``     server marker, selected scenario, catalog digest and names
``PUT /scenario``   body ``{"name": "<scenario>"}`` or ``{"name": null}``;
                    selects a scenario and clears the request log
``GET /requests``   every provider request since the last selection

Standard library only: this file is copied verbatim into the guest and run by
the guest's own ``/usr/bin/python3``.
"""
from __future__ import annotations

import argparse
import hashlib
import http.cookies
import http.server
import ipaddress
import json
import math
import os
import re
import select
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

FIXTURE_MARKER = "hive-price-fixtures"
CONTROL_HOST = "price-fixture.test"
# The hostnames the pinned helpers request (sjc_price.py at 1588c768,
# stocks_fetch.py at 667e4017). Nothing else is redirected.
PROVIDER_HOSTS = (
    "sjc.com.vn",
    "portal.vietcombank.com.vn",
    "xaus.com",
    "fc.yahoo.com",
    "query1.finance.yahoo.com",
)
FIXTURE_HOSTS = PROVIDER_HOSTS + (CONTROL_HOST,)
HOSTS_MARKER = "# hive price fixtures (#1495): disposable test guest only"
HOSTS_ENTRY = "127.0.0.1 " + " ".join(FIXTURE_HOSTS)
PROBE_PATH = "/.well-known/hive-price-fixture"
MARKER_HEADER = "X-Hive-Price-Fixture"
MAX_DELAY_SECONDS = 600
MAX_LOGGED_REQUESTS = 1000
MAX_CONTROL_BODY = 4096
SCENARIO_NAME = re.compile(r"^[a-z0-9-]+/[a-z0-9-]+$")
_SPEC_KEYS = {
    "status", "content_type", "body", "json", "headers", "delay_seconds",
    "require_cookie", "require_crumb", "yahoo_quotes",
}
_QUOTE_FIELDS = ("regularMarketPrice", "regularMarketChange", "regularMarketChangePercent")


class CatalogError(ValueError):
    """The scenario catalog does not describe servable fixture responses."""


def _check_spec(where: str, spec: object) -> None:
    if not isinstance(spec, dict):
        raise CatalogError(f"{where}: response must be an object")
    unknown = set(spec) - _SPEC_KEYS
    if unknown:
        raise CatalogError(f"{where}: unknown keys {sorted(unknown)}")
    status = spec.get("status", 200)
    if not isinstance(status, int) or isinstance(status, bool) or not 200 <= status <= 599:
        raise CatalogError(f"{where}: status must be an integer 200-599")
    bodies = [key for key in ("body", "json", "yahoo_quotes") if key in spec]
    if len(bodies) > 1:
        raise CatalogError(f"{where}: give only one of body, json, yahoo_quotes")
    if "body" in spec and not isinstance(spec["body"], str):
        raise CatalogError(f"{where}: body must be a string")
    if "content_type" in spec and not isinstance(spec["content_type"], str):
        raise CatalogError(f"{where}: content_type must be a string")
    headers = spec.get("headers", {})
    if not isinstance(headers, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and "\n" not in k + v and "\r" not in k + v
        for k, v in headers.items()
    ):
        raise CatalogError(f"{where}: headers must map single-line strings to strings")
    delay = spec.get("delay_seconds", 0)
    if (not isinstance(delay, (int, float)) or isinstance(delay, bool)
            or not math.isfinite(delay) or not 0 <= delay <= MAX_DELAY_SECONDS):
        raise CatalogError(f"{where}: delay_seconds must be 0-{MAX_DELAY_SECONDS}")
    cookie = spec.get("require_cookie")
    if cookie is not None and (not isinstance(cookie, str) or "=" not in cookie):
        raise CatalogError(f"{where}: require_cookie must be 'name=value'")
    crumb = spec.get("require_crumb")
    if crumb is not None and (not isinstance(crumb, str) or not crumb):
        raise CatalogError(f"{where}: require_crumb must be a non-empty string")
    quotes = spec.get("yahoo_quotes")
    if quotes is not None:
        if not isinstance(quotes, dict) or not quotes:
            raise CatalogError(f"{where}: yahoo_quotes must map symbols to quotes")
        for symbol, quote in quotes.items():
            if not isinstance(quote, dict) or set(quote) != set(_QUOTE_FIELDS) or not all(
                isinstance(quote[f], (int, float)) and not isinstance(quote[f], bool) for f in _QUOTE_FIELDS
            ):
                raise CatalogError(f"{where}: quote {symbol!r} needs numeric {', '.join(_QUOTE_FIELDS)}")


def parse_catalog(raw: bytes) -> dict:
    """Validate the catalog; return ``{scenario: {"https://host/path": spec}}``."""
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CatalogError(f"catalog is not JSON: {exc}") from exc
    scenarios = data.get("scenarios") if isinstance(data, dict) else None
    if not isinstance(scenarios, dict) or not scenarios:
        raise CatalogError("catalog needs a non-empty 'scenarios' object")
    parsed = {}
    for name, scenario in scenarios.items():
        if not SCENARIO_NAME.fullmatch(name):
            raise CatalogError(f"scenario name {name!r} must look like 'profile/case'")
        if (not isinstance(scenario, dict) or set(scenario) != {"description", "routes"}
                or not isinstance(scenario["description"], str) or not scenario["description"].strip()):
            raise CatalogError(f"{name}: needs exactly a non-empty description and routes")
        routes = scenario["routes"]
        if not isinstance(routes, dict) or not routes:
            raise CatalogError(f"{name}: routes must be a non-empty object")
        for url, spec in routes.items():
            parts = urllib.parse.urlsplit(url)
            if (parts.scheme != "https" or parts.hostname not in PROVIDER_HOSTS or parts.port
                    or not parts.path.startswith("/") or parts.query or parts.fragment
                    or url != f"https://{parts.hostname}{parts.path}"):
                raise CatalogError(f"{name}: route {url!r} is not https://<provider host>/<path>")
            if parts.path == PROBE_PATH:
                raise CatalogError(f"{name}: {PROBE_PATH} is reserved for the trust probe")
            _check_spec(f"{name} {url}", spec)
        parsed[name] = routes
    return parsed


class FixtureState:
    """Selected scenario and request log, shared by the handler threads."""

    def __init__(self, catalog: dict, catalog_sha256: str) -> None:
        self.catalog = catalog
        self.catalog_sha256 = catalog_sha256
        self._lock = threading.Lock()
        self._scenario: str | None = None
        self._requests: list[dict] = []
        self._seq = 0

    def select(self, name: str | None) -> None:
        if name is not None and name not in self.catalog:
            raise KeyError(name)
        with self._lock:
            self._scenario = name
            self._requests = []

    def health(self) -> dict:
        with self._lock:
            scenario = self._scenario
        return {
            "fixture": FIXTURE_MARKER,
            "scenario": scenario,
            "catalog_sha256": self.catalog_sha256,
            "scenarios": sorted(self.catalog),
        }

    def begin(self, host: str, method: str, path: str, query: str, user_agent: str) -> tuple[dict, dict | None]:
        """Log the request; return the log entry and the matching response spec."""
        with self._lock:
            self._seq += 1
            scenario = self._scenario
            route = f"https://{host}{path}"
            spec = self.catalog[scenario].get(route) if scenario else None
            entry = {
                "seq": self._seq,
                "scenario": scenario,
                "host": host,
                "method": method,
                "path": path,
                "query": query,
                "user_agent": user_agent,
                "route": route if spec is not None else None,
                "received_at": time.time(),
                "finished_at": None,
                "status": None,
                "outcome": "pending",
            }
            self._requests.append(entry)
            del self._requests[:-MAX_LOGGED_REQUESTS]
        return entry, spec

    def finish(self, entry: dict, outcome: str, status: int | None) -> None:
        with self._lock:
            entry.update(outcome=outcome, status=status, finished_at=time.time())

    def requests(self) -> dict:
        with self._lock:
            return {"scenario": self._scenario, "requests": [dict(entry) for entry in self._requests]}


def yahoo_quote_body(quotes: dict, query: str) -> str:
    """Yahoo's v7 quote shape for the requested symbols the scenario knows."""
    symbols = urllib.parse.parse_qs(query).get("symbols", [""])[0].split(",")
    result = [
        {"symbol": symbol, **quotes[symbol]}
        for symbol in dict.fromkeys(s.strip() for s in symbols) if symbol in quotes
    ]
    return json.dumps({"quoteResponse": {"result": result, "error": None}}, ensure_ascii=False)


class FixtureHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = FIXTURE_MARKER
    sys_version = ""

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - stdlib signature
        sys.stderr.write(f"{self.client_address[0]} {format % args}\n")

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        self._dispatch()

    do_HEAD = do_POST = do_PUT = do_GET

    def _host(self) -> str:
        host = (self.headers.get("Host") or "").strip().lower()
        if host.startswith("["):
            return host
        return host.rsplit(":", 1)[0] if ":" in host else host

    def _send(self, status: int, body: bytes, content_type: str, headers: dict | None = None,
              marker: str = "") -> None:
        self.close_connection = True
        self.send_response(status)
        self.send_header(MARKER_HEADER, marker or "1")
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self.wfile.flush()

    def _json(self, status: int, payload: object) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _dispatch(self) -> None:
        host = self._host()
        parts = urllib.parse.urlsplit(self.path)
        if parts.path == PROBE_PATH and host in FIXTURE_HOSTS:
            self._json(200, {"fixture": FIXTURE_MARKER, "host": host})
        elif host == CONTROL_HOST:
            self._control(parts.path)
        elif host in PROVIDER_HOSTS:
            self._provider(host, parts.path, parts.query)
        else:
            self._json(421, {"error": f"{host!r} is not a fixture host"})

    def _control(self, path: str) -> None:
        state: FixtureState = self.server.state
        if self.command == "GET" and path == "/health":
            self._json(200, state.health())
        elif self.command == "GET" and path == "/requests":
            self._json(200, state.requests())
        elif self.command == "PUT" and path == "/scenario":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_CONTROL_BODY:
                    raise ValueError("body length")
                name = json.loads(self.rfile.read(length))["name"]
                if name is not None and not isinstance(name, str):
                    raise ValueError("name")
            except (ValueError, KeyError, TypeError):
                self._json(400, {"error": 'expected {"name": "<scenario>"} or {"name": null}'})
                return
            try:
                state.select(name)
            except KeyError:
                self._json(404, {"error": f"unknown scenario {name!r}", "scenarios": sorted(state.catalog)})
                return
            self._json(200, {"scenario": name})
        else:
            self._json(404, {"error": f"no control endpoint {self.command} {path}"})

    def _provider(self, host: str, path: str, query: str) -> None:
        state: FixtureState = self.server.state
        entry, spec = state.begin(host, self.command, path, query, self.headers.get("User-Agent", ""))
        marker = entry["scenario"] or "none"
        if entry["scenario"] is None:
            status, outcome, body, ctype, headers = 503, "no-scenario", b"no price fixture scenario selected\n", "text/plain", {}
        elif spec is None:
            status, outcome, body, ctype, headers = 404, "unrouted", b"no route in this fixture scenario\n", "text/plain", {}
        else:
            status, outcome, body, ctype, headers = self._response(spec, query)
            delay = spec.get("delay_seconds", 0)
            if outcome == "served" and delay and not self._client_waits(delay):
                state.finish(entry, "client-closed", None)
                return
        try:
            self._send(status, body, ctype, headers, marker)
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
            state.finish(entry, "client-closed", None)
            return
        state.finish(entry, outcome, status)

    def _response(self, spec: dict, query: str) -> tuple[int, str, bytes, str, dict]:
        required = spec.get("require_cookie")
        if required:
            name, _, value = required.partition("=")
            jar = http.cookies.SimpleCookie()
            try:
                jar.load(self.headers.get("Cookie", ""))
            except http.cookies.CookieError:
                pass
            if name not in jar or jar[name].value != value:
                return 401, "rejected", b"fixture cookie missing\n", "text/plain", {}
        crumb = spec.get("require_crumb")
        if crumb and urllib.parse.parse_qs(query).get("crumb", [""])[0] != crumb:
            return 401, "rejected", b'{"finance":{"error":{"code":"Unauthorized"}}}', "application/json", {}
        if "yahoo_quotes" in spec:
            body = yahoo_quote_body(spec["yahoo_quotes"], query).encode()
            ctype = "application/json; charset=utf-8"
        elif "json" in spec:
            body = json.dumps(spec["json"], ensure_ascii=False).encode()
            ctype = "application/json; charset=utf-8"
        else:
            body = spec.get("body", "").encode()
            ctype = "text/plain; charset=utf-8"
        return spec.get("status", 200), "served", body, spec.get("content_type", ctype), spec.get("headers", {})

    def _client_waits(self, seconds: float) -> bool:
        """Hold the response; False as soon as the client hangs up."""
        conn = self.connection
        deadline = time.monotonic() + seconds
        previous = conn.gettimeout()
        try:
            while (remaining := deadline - time.monotonic()) > 0:
                readable, _, _ = select.select([conn], [], [], min(remaining, 0.2))
                if not readable:
                    continue
                conn.settimeout(0.2)
                try:
                    if not conn.recv(1024):
                        return False
                except (TimeoutError, ssl.SSLWantReadError):
                    continue
                except (OSError, ssl.SSLError):
                    return False
            return True
        finally:
            conn.settimeout(previous)


class FixtureServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], context: ssl.SSLContext, state: FixtureState) -> None:
        self.context = context
        self.state = state
        super().__init__(address, FixtureHandler)

    def finish_request(self, request, client_address) -> None:
        # The TLS handshake runs in the request thread, so one slow client
        # cannot hold up the listener.
        request.settimeout(30)
        try:
            tls = self.context.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError) as exc:
            sys.stderr.write(f"TLS handshake from {client_address[0]} failed: {exc}\n")
            return
        try:
            self.RequestHandlerClass(tls, client_address, self)
        finally:
            tls.close()


def server_context(cert: Path, key: Path) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)
    context.set_alpn_protocols(["http/1.1"])
    return context


def load_state(catalog_path: Path) -> FixtureState:
    raw = catalog_path.read_bytes()
    return FixtureState(parse_catalog(raw), hashlib.sha256(raw).hexdigest())


def _notify_ready() -> None:
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.connect(address)
        sock.sendall(b"READY=1")


def serve(args: argparse.Namespace) -> int:
    key = args.key
    if args.key_credential:
        key = Path(os.environ["CREDENTIALS_DIRECTORY"]) / args.key_credential
    state = load_state(args.catalog)
    server = FixtureServer((args.bind, args.port), server_context(args.cert, key), state)
    sys.stderr.write(
        f"serving {len(state.catalog)} scenarios for {', '.join(FIXTURE_HOSTS)} on {args.bind}:{server.server_address[1]}\n"
    )
    _notify_ready()
    server.serve_forever()
    return 0


def check_resolution(hosts=FIXTURE_HOSTS, resolver=socket.getaddrinfo) -> dict:
    """Every fixture host must resolve, and only to loopback."""
    results = {}
    for host in hosts:
        try:
            addresses = sorted({info[4][0] for info in resolver(host, 443, type=socket.SOCK_STREAM)})
        except OSError as exc:
            results[host] = {"ok": False, "error": str(exc)}
            continue
        loopback = bool(addresses) and all(ipaddress.ip_address(a.split("%")[0]).is_loopback for a in addresses)
        results[host] = {"ok": loopback, "addresses": addresses}
        if not loopback:
            results[host]["error"] = "resolves outside loopback; requests could reach the live provider"
    return results


def _marker_ok(raw: bytes, host: str) -> dict:
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"ok": False, "error": f"not the fixture's reply: {raw[:120]!r}"}
    if payload != {"fixture": FIXTURE_MARKER, "host": host}:
        return {"ok": False, "error": f"unexpected reply: {payload!r}"}
    return {"ok": True}


def check_curl(curl: str, hosts=FIXTURE_HOSTS) -> dict:
    """``/usr/bin/curl`` as Stock Market runs it: system trust, no -k, no CA path."""
    results = {}
    for host in hosts:
        try:
            proc = subprocess.run(
                [curl, "-sS", "--fail", "--max-time", "10", f"https://{host}{PROBE_PATH}"],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=20, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            results[host] = {"ok": False, "error": str(exc)}
            continue
        if proc.returncode != 0:
            results[host] = {"ok": False, "error": proc.stderr.decode(errors="replace").strip() or f"exit {proc.returncode}"}
        else:
            results[host] = _marker_ok(proc.stdout, host)
    return results


def check_python(hosts=FIXTURE_HOSTS) -> dict:
    """Python's default context, as the behave control client uses it."""
    results = {}
    context = ssl.create_default_context()
    for host in hosts:
        try:
            with urllib.request.urlopen(f"https://{host}{PROBE_PATH}", context=context, timeout=10) as response:
                results[host] = _marker_ok(response.read(), host)
        except OSError as exc:
            results[host] = {"ok": False, "error": str(exc)}
    return results


def check_curl_cffi(hosts=PROVIDER_HOSTS) -> dict:
    """``curl_cffi`` as SJC Gold calls it (``impersonate="chrome"``), if installed."""
    try:
        import curl_cffi
        from curl_cffi import curl as cffi_curl, requests
    except ImportError as exc:
        return {"installed": False, "ok": True, "detail": f"not importable: {exc}"}
    results = {
        "installed": True,
        "version": getattr(curl_cffi, "__version__", "unknown"),
        "default_cacert": getattr(cffi_curl, "DEFAULT_CACERT", None),
        "hosts": {},
    }
    for host in hosts:
        try:
            response = requests.get(f"https://{host}{PROBE_PATH}", impersonate="chrome", timeout=10)
            results["hosts"][host] = _marker_ok(response.content, host)
        except Exception as exc:  # noqa: BLE001 - curl_cffi raises its own hierarchy
            results["hosts"][host] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    results["ok"] = all(r["ok"] for r in results["hosts"].values())
    return results


def probe(args: argparse.Namespace) -> int:
    checks = {
        "resolution": check_resolution(),
        "curl": check_curl(args.curl),
        "python_ssl": check_python(),
    }
    report = {
        "fixture": FIXTURE_MARKER,
        "checks": checks,
        "curl_cffi": check_curl_cffi(),
    }
    report["ok"] = report["curl_cffi"]["ok"] and all(r["ok"] for c in checks.values() for r in c.values())
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


def ensure_hosts(path: Path = Path("/etc/hosts")) -> None:
    """Restore the fixture mapping after boot, without hiding conflicting mappings."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "r+", encoding="utf-8") as hosts:
        # systemd-resolved reads /etc/hosts as its own user and skips an
        # unreadable file (#1530), so the file must be world-readable.
        os.fchmod(fd, 0o644)
        existing = hosts.read()
        found = False
        for line in existing.splitlines():
            fields = line.split("#", 1)[0].split()
            if set(fields[1:]) & set(FIXTURE_HOSTS):
                if line.strip() != HOSTS_ENTRY or found:
                    raise ValueError(f"conflicting fixture host mapping: {line!r}")
                found = True
        if not found:
            separator = "" if not existing or existing.endswith("\n") else "\n"
            hosts.write(f"{separator}{HOSTS_MARKER}\n{HOSTS_ENTRY}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("serve", help="run the HTTPS fixture server")
    run.add_argument("--catalog", type=Path, required=True)
    run.add_argument("--cert", type=Path, required=True)
    key = run.add_mutually_exclusive_group(required=True)
    key.add_argument("--key", type=Path)
    key.add_argument("--key-credential", help="systemd credential holding the private key")
    run.add_argument("--bind", default="127.0.0.1")
    run.add_argument("--port", type=int, default=443)
    check = sub.add_parser("probe", help="prove the guest's clients reach the fixtures through system trust")
    check.add_argument("--curl", default="/usr/bin/curl")
    sub.add_parser("route-hosts", help="restore the loopback mapping in the booted guest")
    args = parser.parse_args(argv)
    if args.command == "route-hosts":
        ensure_hosts()
        return 0
    return serve(args) if args.command == "serve" else probe(args)


if __name__ == "__main__":
    raise SystemExit(main())
