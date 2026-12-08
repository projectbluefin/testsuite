#!/usr/bin/env python3
"""Stage the deterministic HTTPS price fixtures into a guest before boot (#1495).

SJC Gold and Stock Market fetch prices from fixed public HTTPS hosts. Their
scenarios must not depend on live quotes and must not patch the candidate, so
for a collection profile marked ``"price_fixtures": true`` this runs on the
runner host, as root, against the mounted guest deployment, after the
candidate is staged and before the VM boots:

1. Generate a per-run test CA and a server certificate for every fixture host
   with the ``openssl`` CLI. The CA key lives only in a temporary directory and
   is deleted before this exits, so nothing can mint further certificates the
   guest trusts.
2. Add the CA as a system trust anchor (``/etc/pki/ca-trust/source/anchors``).
   The fixture unit runs ``update-ca-trust extract`` before serving, which
   writes the bundle that both ``/usr/bin/curl`` and Python's default TLS
   context (and through it ``curl_cffi`` >= 0.15) load.
3. Point the provider hostnames and the control host at ``127.0.0.1`` in
   ``/etc/hosts``.
4. Install the server, the scenario catalog, the certificate, its key (root
   only, handed to the server as a systemd credential) and an enabled unit.

A profile without fixtures writes ``{"enabled": false, ...}`` and exits 0. On
any failure it writes ``{"enabled": false, "error": ...}`` and exits 1, so the
install step fails before boot. Standard library plus the ``openssl`` CLI.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from tests.shared import price_fixture_server as fixture  # noqa: E402

COLLECTION = REPO / "tests" / "extensions" / "collection.json"
CATALOG = REPO / "tests" / "extensions" / "fixtures" / "price-scenarios.json"
SERVER = Path(fixture.__file__)
GUEST_DIR = "/etc/hive-price-fixtures"
UNIT_NAME = "hive-price-fixtures.service"
ANCHOR = "etc/pki/ca-trust/source/anchors/hive-price-fixture-ca.pem"
HOSTS_MARKER = fixture.HOSTS_MARKER
# Guest programs the fixtures rely on: present in the pinned GNOME OS runtime
# (freedesktop-sdk ca-certificates, curl, python3), checked before writing.
GUEST_PROGRAMS = ("usr/bin/update-ca-trust", "usr/bin/trust", "usr/bin/curl", "usr/bin/python3")
CERT_DAYS = 2

UNIT = f"""\
[Unit]
Description=Deterministic HTTPS price fixtures for the disposable test guest (#1495)
Before=display-manager.service

[Service]
Type=notify
# "+": refresh the system trust bundle with the staged anchor as root,
# outside the sandbox below.
ExecStartPre=+/usr/bin/python3 {GUEST_DIR}/server.py route-hosts
ExecStartPre=+/usr/bin/update-ca-trust extract
ExecStart=/usr/bin/python3 {GUEST_DIR}/server.py serve --catalog {GUEST_DIR}/scenarios.json --cert {GUEST_DIR}/server.pem --key-credential tls-key --bind 127.0.0.1 --port 443
LoadCredential=tls-key:{GUEST_DIR}/server.key
DynamicUser=yes
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
"""


class StagingError(Exception):
    pass


def uses_fixtures(profile: str, collection_path: Path = COLLECTION) -> bool:
    collection = json.loads(collection_path.read_text(encoding="utf-8"))
    if profile not in collection:
        raise StagingError(f"unknown extension profile {profile!r}")
    flag = collection[profile].get("price_fixtures", False)
    if not isinstance(flag, bool):
        raise StagingError(f"profile {profile}: price_fixtures must be true or false")
    return flag


def _openssl(openssl: str, *args: str, cwd: Path) -> None:
    proc = subprocess.run([openssl, *args], cwd=cwd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise StagingError(f"openssl {args[0]} failed: {proc.stderr.strip()}")


def make_certificates(workdir: Path, hosts=fixture.FIXTURE_HOSTS, openssl: str = "openssl") -> dict:
    """Return PEM bytes for the CA certificate, server certificate and server key."""
    if shutil.which(openssl) is None:
        raise StagingError(f"{openssl} not found on the runner")
    ec = ("-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256")
    _openssl(openssl, "genpkey", *ec, "-out", "ca.key", cwd=workdir)
    _openssl(
        openssl, "req", "-x509", "-new", "-key", "ca.key", "-sha256", "-days", str(CERT_DAYS),
        "-subj", "/O=projectbluefin testsuite/CN=Hive price fixture test CA (disposable guest)",
        "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign",
        "-addext", "subjectKeyIdentifier=hash",
        "-out", "ca.pem", cwd=workdir,
    )
    _openssl(openssl, "genpkey", *ec, "-out", "server.key", cwd=workdir)
    _openssl(openssl, "req", "-new", "-key", "server.key", "-subj", f"/CN={hosts[0]}", "-out", "server.csr", cwd=workdir)
    (workdir / "server.ext").write_text(
        "basicConstraints=critical,CA:FALSE\n"
        "keyUsage=critical,digitalSignature\n"
        "extendedKeyUsage=serverAuth\n"
        "subjectKeyIdentifier=hash\n"
        "authorityKeyIdentifier=keyid:always\n"
        f"subjectAltName={','.join(f'DNS:{h}' for h in hosts)}\n",
        encoding="ascii",
    )
    _openssl(
        openssl, "x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
        "-set_serial", f"0x{os.urandom(16).hex()}", "-days", str(CERT_DAYS), "-sha256",
        "-extfile", "server.ext", "-out", "server.pem", cwd=workdir,
    )
    return {name: (workdir / name).read_bytes() for name in ("ca.pem", "server.pem", "server.key")}


def _write(path: Path, data: bytes, mode: int) -> None:
    """Create ``path`` (never through a symlink, never over an existing file)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
    os.chmod(path, mode)


def _real_dir(root: Path, relative: str) -> Path:
    current = root
    for part in Path(relative).parts:
        current = current / part
        if current.is_symlink() or not current.is_dir():
            raise StagingError(f"guest path {current} is missing, not a directory or a symlink")
    return current


def _hosts_addition(root: Path) -> tuple[Path, str]:
    """The ``/etc/hosts`` path and the text to append; refuses a guest that already routes a fixture host."""
    hosts = _real_dir(root, "etc") / "hosts"
    if hosts.is_symlink():
        raise StagingError(f"refusing to write through symlink {hosts}")
    existing = hosts.read_text(encoding="utf-8") if hosts.exists() else ""
    if HOSTS_MARKER in existing:
        raise StagingError(f"{hosts} already has fixture entries; the guest is not fresh")
    for line in existing.splitlines():
        fields = line.split("#", 1)[0].split()
        if set(fields[1:]) & set(fixture.FIXTURE_HOSTS):
            raise StagingError(f"{hosts} already maps a fixture host: {line.strip()!r}")
    separator = "" if not existing or existing.endswith("\n") else "\n"
    return hosts, f"{separator}{HOSTS_MARKER}\n127.0.0.1 {' '.join(fixture.FIXTURE_HOSTS)}\n"


def stage(profile: str, root: Path, collection_path: Path = COLLECTION, catalog_path: Path = CATALOG,
          openssl: str = "openssl") -> dict:
    if not uses_fixtures(profile, collection_path):
        return {"enabled": False, "profile": profile, "reason": "profile does not use the price fixtures"}
    missing = [p for p in GUEST_PROGRAMS if not (root / p).exists()]
    if missing:
        raise StagingError(f"guest lacks {', '.join('/' + p for p in missing)}")
    anchors = _real_dir(root, str(Path(ANCHOR).parent))
    systemd = _real_dir(root, "etc/systemd/system")
    catalog_raw = catalog_path.read_bytes()
    try:
        catalog = fixture.parse_catalog(catalog_raw)
    except fixture.CatalogError as exc:
        raise StagingError(f"scenario catalog: {exc}") from exc
    guest_dir = root / GUEST_DIR.lstrip("/")
    if guest_dir.exists() or guest_dir.is_symlink():
        raise StagingError(f"{guest_dir} already exists; the guest is not fresh")
    wants = systemd / "multi-user.target.wants"
    if wants.is_symlink() or (wants.exists() and not wants.is_dir()):
        raise StagingError(f"{wants} is not a plain directory")
    resolved = _real_dir(root, "etc/systemd") / "resolved.conf.d"
    if resolved.is_symlink() or (resolved.exists() and not resolved.is_dir()):
        raise StagingError(f"{resolved} is not a plain directory")
    resolved_dropin = resolved / "99-hive-price-fixtures.conf"
    if resolved_dropin.exists() or resolved_dropin.is_symlink():
        raise StagingError(f"{resolved_dropin} already exists; the guest is not fresh")
    hosts_path, hosts_text = _hosts_addition(root)

    # Every refusal above happens before the guest is written to.
    with tempfile.TemporaryDirectory(prefix="price-fixture-ca-") as tmp:
        pems = make_certificates(Path(tmp), openssl=openssl)

    _write(anchors / Path(ANCHOR).name, pems["ca.pem"], 0o644)
    guest_dir.mkdir(mode=0o755)
    _write(guest_dir / "server.py", SERVER.read_bytes(), 0o644)
    _write(guest_dir / "scenarios.json", catalog_raw, 0o644)
    _write(guest_dir / "server.pem", pems["server.pem"], 0o644)
    _write(guest_dir / "server.key", pems["server.key"], 0o600)
    resolved.mkdir(mode=0o755, exist_ok=True)
    _write(resolved_dropin, b"[Resolve]\nReadEtcHosts=yes\n", 0o644)
    _write(systemd / UNIT_NAME, UNIT.encode(), 0o644)
    wants.mkdir(mode=0o755, exist_ok=True)
    os.symlink(f"/etc/systemd/system/{UNIT_NAME}", wants / UNIT_NAME)
    fd = os.open(hosts_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "a", encoding="utf-8") as out:
        # systemd-resolved reads /etc/hosts as its own user; a 0700 file (seen on
        # the GNOME OS guest, #1530) makes it skip the file and ask real DNS.
        os.fchmod(fd, 0o644)
        out.write(hosts_text)

    ca_der = ssl.PEM_cert_to_DER_cert(pems["ca.pem"].decode("ascii"))
    return {
        "enabled": True,
        "profile": profile,
        "hosts": list(fixture.FIXTURE_HOSTS),
        "control_host": fixture.CONTROL_HOST,
        "ca_sha256": hashlib.sha256(ca_der).hexdigest(),
        "certificate_days": CERT_DAYS,
        "catalog_sha256": hashlib.sha256(catalog_raw).hexdigest(),
        "scenarios": sorted(catalog),
        "server_sha256": hashlib.sha256(SERVER.read_bytes()).hexdigest(),
        "guest_paths": {
            "anchor": "/" + ANCHOR,
            "server": f"{GUEST_DIR}/server.py",
            "unit": f"/etc/systemd/system/{UNIT_NAME}",
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("profile", help="key in tests/extensions/collection.json")
    parser.add_argument("--root", type=Path, required=True, help="mounted guest deployment root")
    parser.add_argument("--output", type=Path, required=True, help="report JSON to write")
    args = parser.parse_args(argv)
    try:
        report = stage(args.profile, args.root)
        rc = 0
    except (StagingError, OSError) as exc:
        report = {"enabled": False, "profile": args.profile, "error": str(exc)}
        print(f"::error::price fixture staging failed: {exc}", file=sys.stderr)
        rc = 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
