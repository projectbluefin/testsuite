"""Behave-side control client for the guest's HTTPS price fixtures (#1495).

Steps run as the desktop user in the disposable guest and talk to the fixture
server through the same system trust store and ``/etc/hosts`` routing the
price helpers use: no ``cafile`` and no address override in the guest. Both
parameters exist so unit tests can drive a server on an unprivileged port.

Typical scenario flow::

    select_scenario("stock-market/partial")
    ...enable the extension and wait for the card...
    served = served_requests()   # what the helper actually asked for
    clear_scenario()             # in cleanup

The catalog lives in ``tests/extensions/fixtures/price-scenarios.json``; see
``tests/shared/price_fixture_server.py`` for the response semantics.
"""
from __future__ import annotations

import http.client
import json
import socket
import ssl

from tests.shared.price_fixture_server import CONTROL_HOST, FIXTURE_MARKER


class FixtureControlError(AssertionError):
    """The fixture server refused or could not be reached; a harness failure."""


class _Connection(http.client.HTTPSConnection):
    """HTTPS to ``CONTROL_HOST`` with SNI and verification on that name, optionally via another address."""

    def __init__(self, connect_to, context, timeout):
        port = connect_to[1] if connect_to else 443
        super().__init__(CONTROL_HOST, port, context=context, timeout=timeout)
        self._connect_to = connect_to

    def connect(self):
        if not self._connect_to:
            super().connect()
            return
        raw = socket.create_connection(self._connect_to, self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=CONTROL_HOST)


def _call(method, path, body=None, *, connect_to=None, cafile=None, timeout=10.0):
    context = ssl.create_default_context(cafile=cafile)
    conn = _Connection(connect_to, context, timeout)
    try:
        payload = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        conn.request(method, path, body=payload, headers=headers)
        response = conn.getresponse()
        raw = response.read()
    except (OSError, http.client.HTTPException) as exc:
        raise FixtureControlError(f"price fixture control {method} {path} failed: {exc}") from exc
    finally:
        conn.close()
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FixtureControlError(f"price fixture control {method} {path}: not JSON: {raw[:200]!r}") from exc
    if response.status != 200:
        raise FixtureControlError(f"price fixture control {method} {path}: HTTP {response.status}: {data}")
    return data


def health(**kwargs) -> dict:
    data = _call("GET", "/health", **kwargs)
    if data.get("fixture") != FIXTURE_MARKER:
        raise FixtureControlError(f"{CONTROL_HOST} is not the price fixture server: {data}")
    return data


def select_scenario(name: str, **kwargs) -> dict:
    """Serve ``name`` from now on and start a fresh request log."""
    return _call("PUT", "/scenario", {"name": name}, **kwargs)


def clear_scenario(**kwargs) -> dict:
    """Back to the unselected state: every provider request gets a 503."""
    return _call("PUT", "/scenario", {"name": None}, **kwargs)


def served_requests(**kwargs) -> list[dict]:
    """Provider requests since the last selection, oldest first."""
    return _call("GET", "/requests", **kwargs)["requests"]
