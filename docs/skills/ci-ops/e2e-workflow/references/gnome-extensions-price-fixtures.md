---
name: gnome-extensions-price-fixtures
description: "Deep dive: deterministic HTTPS price fixtures with a per-run trusted test CA for the SJC Gold and Stock Market guests (#1495)"
metadata:
  type: reference
  audience: agents
  maturity: draft
---
# HTTPS price fixtures for the price widgets (#1495)

Companion to [gnome-extensions-staging.md](gnome-extensions-staging.md). SJC Gold and Stock
Market fetch prices from fixed public HTTPS hosts. Their scenarios must not use live quotes
as the oracle and must not patch the candidate or stub its helper output, so the guest
answers those hosts itself, with a certificate its own clients trust.

> **Status:** staging, server, catalog and in-guest probe are wired into `gnome-e2e`.
> Nothing exercises them on GNOME OS yet: the `sjc-gold` and `stock-market` workflow
> profiles are #1498, the price scenarios #1497, the `curl_cffi` install #1496.

## What gets staged (`scripts/stage_price_fixtures.py`, before boot)

Only for a collection profile with `"price_fixtures": true`
(`tests/extensions/collection.json`); every other profile gets
`{"enabled": false}` in `results/price-fixtures.json` and an untouched guest.

| Guest path | What |
| --- | --- |
| `/etc/pki/ca-trust/source/anchors/hive-price-fixture-ca.pem` | Per-run test CA; its key is deleted on the runner before boot |
| `/etc/hive-price-fixtures/server.py` | Copy of `tests/shared/price_fixture_server.py` |
| `/etc/hive-price-fixtures/scenarios.json` | Copy of `tests/extensions/fixtures/price-scenarios.json` |
| `/etc/hive-price-fixtures/server.pem`, `server.key` (0600) | Leaf for every fixture host, 2 days |
| `/etc/hosts` | One marked line: the five provider hosts and `price-fixture.test` → `127.0.0.1` |
| `/etc/systemd/system/hive-price-fixtures.service` | Enabled in `multi-user.target` |

The unit runs `update-ca-trust extract` as root (`ExecStartPre=+`), then the server as a
`DynamicUser` with only `CAP_NET_BIND_SERVICE`, on `127.0.0.1:443`. The key reaches it as a
systemd credential. Every refusal (missing `update-ca-trust`/`trust`/`curl`/`python3`,
symlinked `/etc/hosts`, a fixture host already mapped, a non-fresh guest) happens before
the first write, and fails the install step.

## Why each client trusts it

| Client | Trust source | Evidence |
| --- | --- | --- |
| `/usr/bin/curl` (Stock Market) | freedesktop-sdk builds curl with `CURL_CA_BUNDLE=none`, so OpenSSL's default `/etc/pki/tls/cert.pem` → `/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem`, written by `update-ca-trust` | `curl.bst`, `ca-certificates.bst`, `openssl.bst` (`--openssldir=/etc/pki/tls`) |
| `curl_cffi` (SJC Gold) | `curl_cffi.curl._default_cacert()`: `SSL_CERT_FILE`/`CURL_CA_BUNDLE`/`REQUESTS_CA_BUNDLE`, else `ssl.get_default_verify_paths().cafile` (same bundle), else certifi | Present in 0.15.0+; 0.13 and 0.14 use certifi only |
| Python `ssl.create_default_context()` (control client, probe) | Same OpenSSL default paths | — |

**Pin `curl_cffi` >= 0.15.0 (#1496).** An older pin falls back to certifi, ignores the
anchor and fails the probe; do not "fix" that with `SSL_CERT_FILE` in the Shell's
environment.

Routing is `/etc/hosts`, not a proxy: the helpers set no proxy, and GNOME OS resolves
through `nss-resolve`. `systemd-resolved` treats a name listed in `/etc/hosts` as
authoritative for all record types (`etc_hosts_lookup_by_name`), so an IPv4-only entry
yields no AAAA and never falls through to DNS.

## The probe (after the GDM restart)

`gnome-e2e` checks `systemctl is-active hive-price-fixtures.service`, then runs
`server.py probe` as `bluefin-test` with `env -i` and `PATH=/usr/bin:/bin` (no CA variables).
Output: `results/price-fixtures-probe.json`. It requires, for every fixture host:

- `getaddrinfo` returns loopback addresses only;
- `/usr/bin/curl --fail` (no `-k`, no `--cacert`) and `urllib` get the server's own
  `/.well-known/hive-price-fixture` reply;
- `curl_cffi` (`impersonate="chrome"`, as the helper calls it) gets that reply for the
  provider hosts, when importable. Not installed is recorded, not a failure, until #1496.

Any failure fails the step before behave starts.

## Control API and catalog

Steps use `tests/shared/price_fixtures.py` (system trust and routing, no overrides in the
guest): `select_scenario(name)` (clears the log), `clear_scenario()`, `served_requests()`,
`health()`. Endpoints on `https://price-fixture.test`: `GET /health`, `PUT /scenario`
`{"name": ...}`, `GET /requests`.

| Situation | Server answer |
| --- | --- |
| No scenario selected | 503, logged `no-scenario` |
| Route missing in the scenario | 404, logged `unrouted` |
| `require_cookie` / `require_crumb` not met | 401, logged `rejected` (the Yahoo cookie → crumb → quote chain is real) |
| `delay_seconds` and the client hangs up | nothing sent, logged `client-closed` with `received_at`/`finished_at` |
| `yahoo_quotes` | `quoteResponse` for the requested `symbols` the scenario knows, in request order |

Each log entry also carries host, path, query and `User-Agent` (curl_cffi's Chrome string
vs the helper's Safari string tells the clients apart). Catalog scenarios, keyed
`<profile>/<case>`: `success`, `partial` (SJC: spot 503; Stock: only `BTC-USD` and `^GSPC`),
`failure` (SJC price 500; Yahoo quote 500), `delayed` (120 s, longer than the helpers' 10 s
and 5 s limits). Prices are deliberately unlike live ones (SJC 1L sell 125,670,000,
`BTC-USD` 12345.67). `parse_catalog` rejects non-provider hosts, ports, queries, the probe
path, unknown keys and delays above 600 s, at staging time and in unit tests.

## Reproduce locally (no guest)

```bash
python3 -m pytest tests/unit/test_price_fixtures.py -q
```

Those tests drive a real server with `curl --connect-to` and the control client. To run the
pinned helpers themselves: `stocks_fetch.py` with `CURL` pointed at a shim that adds
`--cacert` and `--connect-to ::127.0.0.1:<port>`; `sjc_price.py` inside `unshare -rn`
(loopback up, server on 443) with `SSL_CERT_FILE` and `CurlOpt.RESOLVE` (curl_cffi rejects
list-valued `CONNECT_TO`). A host `/etc/hosts` bind mount does not work under
`systemd-resolved`, which reads the host's file.
