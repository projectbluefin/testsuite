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

> **Status:** staging, server, catalog, in-guest probe (#1495), and fixture-driven Behave
> scenarios (#1497) are in place. The `curl_cffi` install (#1496) and the `sjc-gold` and
> `stock-market` workflow profiles (#1498) can now exercise them on GNOME OS; no green run
> is recorded yet.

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

The unit restores the mapping in the booted `/etc/hosts` and runs `update-ca-trust extract`
as root (`ExecStartPre=+`), then starts the server as a `DynamicUser` with only
`CAP_NET_BIND_SERVICE`, on `127.0.0.1:443`. Restoring the mapping is idempotent and
refuses conflicting host entries and leaves `/etc/hosts` mode `0644` so
`systemd-resolved` can read it. A staged `resolved.conf.d` drop-in enables
`ReadEtcHosts` even if the image disables it. The key reaches the server as a systemd
credential. Staging refuses missing guest programs, symlinked `/etc/hosts`, existing
fixture mappings and non-fresh guests before the first write.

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
  provider hosts, when importable. For `sjc_gold`, `gnome-e2e` installs it before the probe
  and fails the step if installing or importing it fails (#1496); for profiles that do not
  install it (such as `stock_market`), `server.py probe` records `installed: false` without
  failing.

Any failure fails the step before behave starts.
On probe failure, `results/price-fixtures-routing.txt` records the guest's hosts file,
NSS configuration, resolver queries, `ReadEtcHosts` configuration and `/etc` mount.
Run 47487524691 showed all provider names resolving outside loopback, but did not
capture enough information to distinguish a replaced hosts file from resolver settings.
Run 47545184841 (after the boot-time routing fix) did: the guest `/etc/hosts` was mode
`0700` root-only, so `systemd-resolved` logged `Failed to open /etc/hosts: Permission
denied` and sent every name to real DNS, and `price-fixture.test` was not found. Staging
and the boot-time `route-hosts` step now set `/etc/hosts` to `0644`; a mapping line in a
file the resolver cannot read does nothing, so check the mode before the contents.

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

## Scenarios and candidate caveats (#1497)

Fixture-driven scenarios live in `tests/extensions/features/sjc_gold.feature` and
`tests/extensions/features/stock_market.feature` (step helpers in
`tests/extensions/features/steps/price_fixture_steps.py` and `stock_market_steps.py`).
Each profile covers `success`, `partial`, `failure` (plus Stock Market cache fallback
`success` → `failure`), and `delayed` cancellation while preserving the existing
missing-`curl_cffi` and nonzero-exit fault-injection scenarios.

Three candidate details matter when maintaining or debugging runs (#1498):

- **SJC Gold `formatDecimal` bug (`gnome-extensions-hive/sjc-gold-binhnguyensoft.com#12`, PR #29):**
  the currently pinned `1588c768` revision calls undefined `formatDecimal(data.spot_usd_oz)` at
  `extension.js:458`, throwing `ReferenceError` on every `success` and `partial` response (which
  also trips `is_shell_journal_error`). Do not patch the candidate in `testsuite` or weaken the
  scenario assertions (`XAU/USD: 2.345,67` / `XAU/USD: —`); pin the fixed revision once upstream
  merges #29.
- **Stock Market detached `/usr/bin/curl` on cancellation:** `stocks_fetch.py` spawns
  `/usr/bin/curl` with `start_new_session=True` and `--max-time 5`. Disabling the extension sends
  `SIGKILL` via `Gio.Subprocess.force_exit()`, which kills `stocks_fetch.py` immediately while the
  detached `curl` keeps the delayed connection open until its 5 s `--max-time` expires and closes
  the socket (`client-closed`). The `stock-market/delayed` scenario therefore checks immediate
  `stocks_fetch.py` removal, waits up to 15 s (far below the 120 s fixture delay) for
  `client-closed`, and then bounds the post-teardown `curl` reap check to 5 s.
- **Stock Market quote cache isolation:** `stocks_fetch.py` writes
  `${XDG_CACHE_HOME:-$HOME/.cache}/stock-market@binhnguyensoft.com/quotes.json` on every live or
  partial response. Fixture scenarios explicitly clear and restore that file in
  `extension_cleanups` so a prior `success` scenario never silently turns a cold `failure` or
  `partial` scenario into a cache hit.

## Reproduce locally (no guest)

```bash
python3 -m pytest tests/unit/test_price_fixtures.py tests/unit/test_price_fixture_scenarios.py -q
```

Those tests drive a real server with `curl --connect-to` and the control client. To run the
pinned helpers themselves: `stocks_fetch.py` with `CURL` pointed at a shim that adds
`--cacert` and `--connect-to ::127.0.0.1:<port>`; `sjc_price.py` inside `unshare -rn`
(loopback up, server on 443) with `SSL_CERT_FILE` and `CurlOpt.RESOLVE` (curl_cffi rejects
list-valued `CONNECT_TO`). A host `/etc/hosts` bind mount does not work under
`systemd-resolved`, which reads the host's file.
