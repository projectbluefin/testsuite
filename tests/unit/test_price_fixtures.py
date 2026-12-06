"""Unit tests for the deterministic HTTPS price fixtures (#1495).

A real fixture server runs on an unprivileged loopback port with a certificate
from ``scripts/stage_price_fixtures.py``. ``curl`` reaches it with
``--connect-to`` (Host and SNI stay the provider's name) and the control client
with ``connect_to``; both verify against the generated CA, so a certificate the
guest's clients would reject fails here too.
"""
import json
import hashlib
import os
import shutil
import socket
import ssl
import subprocess
import threading
import time
from pathlib import Path

import pytest

from scripts import stage_price_fixtures as staging
from tests.shared import price_fixture_server as srv
from tests.shared import price_fixtures as client

pytestmark = pytest.mark.skipif(
    shutil.which("openssl") is None or shutil.which("curl") is None, reason="needs the openssl and curl CLIs"
)

YAHOO = "https://query1.finance.yahoo.com"


# curl honours the host's proxy variables, so on a machine that sets
# HTTPS_PROXY the loopback request would go to the proxy instead of the
# fixture. Point every proxy variable at a closed port: a call that forgets
# --noproxy then fails here, not only on machines behind a proxy.
@pytest.fixture(autouse=True)
def dead_proxy(monkeypatch):
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="module")
def pems(tmp_path_factory):
    workdir = tmp_path_factory.mktemp("pki")
    out = staging.make_certificates(workdir)
    for name, data in out.items():
        (workdir / f"staged-{name}").write_bytes(data)
    return workdir


# Per test, not per module: under xdist a module fixture outlives the test and
# its serve_forever thread would keep calling time.monotonic while other
# modules' tests in the same worker have it patched.
@pytest.fixture
def server(pems):
    state = srv.load_state(staging.CATALOG)
    context = srv.server_context(pems / "staged-server.pem", pems / "staged-server.key")
    httpd = srv.FixtureServer(("127.0.0.1", 0), context, state)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def ctl(server, pems):
    kwargs = {"connect_to": ("127.0.0.1", server.server_address[1]), "cafile": str(pems / "staged-ca.pem")}
    client.clear_scenario(**kwargs)
    return kwargs


def _curl(server, pems, url, *args):
    proc = subprocess.run(
        ["curl", "-sS", "--noproxy", "*", "--max-time", "10", "--cacert", str(pems / "staged-ca.pem"),
         "--connect-to", f"::127.0.0.1:{server.server_address[1]}", "-w", "\n%{http_code}", *args, url],
        capture_output=True, text=True, timeout=30, check=True,
    )
    body, _, code = proc.stdout.rpartition("\n")
    return int(code), body


def _catalog(routes):
    return json.dumps({"scenarios": {"sjc-gold/x": {"description": "d", "routes": routes}}}).encode()


def test_repo_catalog_offers_every_case_for_both_price_profiles():
    names = set(srv.parse_catalog(staging.CATALOG.read_bytes()))
    for profile in ("sjc-gold", "stock-market"):
        assert {f"{profile}/{case}" for case in ("success", "partial", "failure", "delayed")} <= names


@pytest.mark.parametrize("routes", [
    {"https://example.com/x": {}},
    {"http://sjc.com.vn/x": {}},
    {"https://sjc.com.vn:8443/x": {}},
    {"https://sjc.com.vn/x?y=1": {}},
    {f"https://sjc.com.vn{srv.PROBE_PATH}": {}},
    {"https://sjc.com.vn/x": {"delay_seconds": srv.MAX_DELAY_SECONDS + 1}},
    {"https://sjc.com.vn/x": {"body": "a", "json": {}}},
    {"https://sjc.com.vn/x": {"status": 99}},
    {"https://sjc.com.vn/x": {"headers": {"Set-Cookie": "a=b\r\nX: y"}}},
    {"https://sjc.com.vn/x": {"yahoo_quotes": {"A": {"regularMarketPrice": 1}}}},
    {"https://sjc.com.vn/x": {"typo": 1}},
])
def test_catalog_rejects_routes_the_server_cannot_serve_faithfully(routes):
    with pytest.raises(srv.CatalogError):
        srv.parse_catalog(_catalog(routes))


def test_unselected_and_unrouted_requests_fail_visibly(server, pems, ctl):
    assert _curl(server, pems, "https://sjc.com.vn/GoldPrice/Services/PriceService.ashx")[0] == 503
    assert [r["outcome"] for r in client.served_requests(**ctl)] == ["no-scenario"]
    client.select_scenario("sjc-gold/success", **ctl)
    assert _curl(server, pems, "https://sjc.com.vn/not-a-route")[0] == 404
    assert [(r["outcome"], r["route"]) for r in client.served_requests(**ctl)] == [("unrouted", None)]
    with pytest.raises(client.FixtureControlError, match="404"):
        client.select_scenario("sjc-gold/no-such-case", **ctl)


def test_yahoo_flow_needs_the_cookie_and_crumb_and_filters_symbols(server, pems, ctl, tmp_path):
    client.select_scenario("stock-market/partial", **ctl)
    jar = str(tmp_path / "jar")
    assert _curl(server, pems, f"{YAHOO}/v1/test/getcrumb")[0] == 401
    assert _curl(server, pems, "https://fc.yahoo.com", "-c", jar)[0] == 404
    code, crumb = _curl(server, pems, f"{YAHOO}/v1/test/getcrumb", "-b", jar)
    assert (code, crumb) == (200, "hiveFixtureCrumb")
    query = ["-G", "--data-urlencode", "symbols=MBB.VN,^GSPC,BTC-USD"]
    assert _curl(server, pems, f"{YAHOO}/v7/finance/quote", "-b", jar, *query, "--data-urlencode", "crumb=wrong")[0] == 401
    code, body = _curl(server, pems, f"{YAHOO}/v7/finance/quote", "-b", jar, *query, "--data-urlencode", f"crumb={crumb}")
    assert code == 200
    result = json.loads(body)["quoteResponse"]["result"]
    assert [q["symbol"] for q in result] == ["^GSPC", "BTC-USD"]
    assert result[1]["regularMarketPrice"] == 12345.67
    outcomes = [(r["path"], r["outcome"], r["status"]) for r in client.served_requests(**ctl)]
    assert outcomes == [
        ("/v1/test/getcrumb", "rejected", 401),
        ("/", "served", 404),
        ("/v1/test/getcrumb", "served", 200),
        ("/v7/finance/quote", "rejected", 401),
        ("/v7/finance/quote", "served", 200),
    ]


def test_client_hangup_during_a_delayed_answer_is_recorded(server, pems, ctl):
    client.select_scenario("sjc-gold/delayed", **ctl)
    context = ssl.create_default_context(cafile=str(pems / "staged-ca.pem"))
    with socket.create_connection(("127.0.0.1", server.server_address[1])) as raw:
        with context.wrap_socket(raw, server_hostname="sjc.com.vn") as tls:
            tls.sendall(b"GET /GoldPrice/Services/PriceService.ashx HTTP/1.1\r\nHost: sjc.com.vn\r\n\r\n")
            deadline = time.monotonic() + 5
            while not client.served_requests(**ctl) and time.monotonic() < deadline:
                time.sleep(0.05)
            assert client.served_requests(**ctl)[0]["outcome"] == "pending"
    deadline = time.monotonic() + 5
    while (entry := client.served_requests(**ctl)[0])["outcome"] == "pending" and time.monotonic() < deadline:
        time.sleep(0.05)
    assert entry["outcome"] == "client-closed"
    assert entry["status"] is None
    assert entry["finished_at"] - entry["received_at"] < 5


def test_probe_accepts_only_the_fixtures_own_reply(server, pems, tmp_path):
    shim = tmp_path / "curl"
    shim.write_text(
        f"#!/bin/sh\nexec curl --noproxy '*' --cacert {pems / 'staged-ca.pem'} "
        f"--connect-to ::127.0.0.1:{server.server_address[1]} \"$@\"\n"
    )
    shim.chmod(0o755)
    ok = srv.check_curl(str(shim), hosts=srv.FIXTURE_HOSTS)
    assert all(r["ok"] for r in ok.values()), ok
    assert not srv.check_curl(str(shim), hosts=("example.org",))["example.org"]["ok"]


@pytest.mark.parametrize(("addresses", "ok"), [
    (["127.0.0.1"], True),
    (["127.0.0.1", "::1"], True),
    (["127.0.0.1", "188.114.97.1"], False),
    ([], False),
])
def test_resolution_check_rejects_any_route_to_the_live_provider(addresses, ok):
    def resolver(host, port, type):
        return [(socket.AF_INET, type, 6, "", (a, port)) for a in addresses]

    assert srv.check_resolution(hosts=("xaus.com",), resolver=resolver)["xaus.com"]["ok"] is ok


def _guest(tmp_path: Path, hosts: str = "127.0.0.1 localhost\n") -> Path:
    root = tmp_path / "deploy"
    for program in staging.GUEST_PROGRAMS:
        (root / program).parent.mkdir(parents=True, exist_ok=True)
        (root / program).touch()
    (root / staging.ANCHOR).parent.mkdir(parents=True)
    (root / "etc/systemd/system").mkdir(parents=True)
    (root / "etc/hosts").write_text(hosts)
    return root


def test_staging_trusts_only_a_ca_whose_key_never_reaches_the_guest(tmp_path):
    root = _guest(tmp_path)
    report = staging.stage("stock-market", root)
    guest = root / "etc/hive-price-fixtures"
    assert (guest / "server.key").stat().st_mode & 0o777 == 0o600
    keys = [p for p in root.rglob("*") if p.is_file() and b"PRIVATE KEY" in p.read_bytes()]
    assert keys == [guest / "server.key"]
    anchor = root / staging.ANCHOR
    for host in srv.FIXTURE_HOSTS:
        subprocess.run(
            ["openssl", "verify", "-x509_strict", "-purpose", "sslserver", "-verify_hostname", host,
             "-CAfile", str(anchor), str(guest / "server.pem")],
            check=True, capture_output=True,
        )
    der = ssl.PEM_cert_to_DER_cert(anchor.read_text())
    assert report["ca_sha256"] == hashlib.sha256(der).hexdigest()
    assert (root / "etc/hosts").read_text().splitlines()[-1] == "127.0.0.1 " + " ".join(srv.FIXTURE_HOSTS)
    wants = root / "etc/systemd/system/multi-user.target.wants" / staging.UNIT_NAME
    assert os.readlink(wants) == f"/etc/systemd/system/{staging.UNIT_NAME}"
    assert (guest / "server.py").read_bytes() == Path(srv.__file__).read_bytes()
    assert (root / "etc/systemd/resolved.conf.d/99-hive-price-fixtures.conf").read_text() == (
        "[Resolve]\nReadEtcHosts=yes\n"
    )
    assert "server.py route-hosts" in (root / "etc/systemd/system" / staging.UNIT_NAME).read_text()


@pytest.mark.parametrize("initial", [
    "127.0.0.1 localhost\n",
    "127.0.0.1 localhost",
    f"127.0.0.1 localhost\n{srv.HOSTS_MARKER}\n{srv.HOSTS_ENTRY}\n",
])
def test_boot_routing_restores_missing_mapping_and_is_idempotent(tmp_path, initial):
    hosts = tmp_path / "hosts"
    hosts.write_text(initial)
    srv.ensure_hosts(hosts)
    srv.ensure_hosts(hosts)
    assert hosts.read_text().splitlines().count(srv.HOSTS_ENTRY) == 1
    assert hosts.read_text().splitlines()[0] == "127.0.0.1 localhost"


def test_boot_routing_makes_hosts_readable_by_the_resolver(tmp_path):
    hosts = tmp_path / "hosts"
    hosts.write_text("127.0.0.1 localhost\n")
    hosts.chmod(0o700)
    srv.ensure_hosts(hosts)
    assert hosts.stat().st_mode & 0o777 == 0o644


def test_staging_makes_hosts_readable_by_the_resolver(tmp_path):
    root = _guest(tmp_path)
    (root / "etc/hosts").chmod(0o700)
    staging.stage("stock-market", root)
    assert (root / "etc/hosts").stat().st_mode & 0o777 == 0o644


@pytest.mark.parametrize("existing", [
    "192.0.2.1 query1.finance.yahoo.com\n",
    f"{srv.HOSTS_ENTRY}\n192.0.2.1 xaus.com\n",
    f"{srv.HOSTS_ENTRY}\n{srv.HOSTS_ENTRY}\n",
])
def test_boot_routing_refuses_conflicting_mappings(tmp_path, existing):
    hosts = tmp_path / "hosts"
    hosts.write_text(existing)
    with pytest.raises(ValueError, match="conflicting"):
        srv.ensure_hosts(hosts)
    assert hosts.read_text() == existing


def test_boot_routing_refuses_symlink(tmp_path):
    target = tmp_path / "target"
    target.write_text("127.0.0.1 localhost\n")
    hosts = tmp_path / "hosts"
    hosts.symlink_to(target)
    with pytest.raises(OSError):
        srv.ensure_hosts(hosts)
    assert target.read_text() == "127.0.0.1 localhost\n"


def test_profiles_without_fixtures_leave_the_guest_untouched(tmp_path):
    root = _guest(tmp_path)
    before = sorted(p.relative_to(root) for p in root.rglob("*"))
    assert staging.stage("just-perfection", root)["enabled"] is False
    assert sorted(p.relative_to(root) for p in root.rglob("*")) == before


@pytest.mark.parametrize("prepare", [
    lambda root: (root / "etc/hosts").write_text("10.0.0.5 query1.finance.yahoo.com\n"),
    lambda root: ((root / "etc/hosts").unlink(), (root / "etc/hosts").symlink_to("/etc/hosts")),
    lambda root: (root / "usr/bin/update-ca-trust").unlink(),
    lambda root: (root / "etc/hive-price-fixtures").mkdir(),
])
def test_staging_refuses_a_guest_it_cannot_route_faithfully(tmp_path, prepare):
    root = _guest(tmp_path)
    prepare(root)
    out = tmp_path / "report.json"
    assert staging.main(["sjc-gold", "--root", str(root), "--output", str(out)]) == 1
    report = json.loads(out.read_text())
    assert report["enabled"] is False and report["error"]
    assert not (root / staging.ANCHOR).exists()
    assert "127.0.0.1 sjc.com.vn" not in (root / "etc/hosts").read_text()
