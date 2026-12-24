"""Run Bluefin Server's installer harness and judge the evidence it keeps.

``projectbluefin/server`` owns the VM: ``scripts/dogfood-installer.sh`` boots
QEMU, types on the guest keyboard and reads the console. This module only
starts that script, reads the logs and framebuffer dumps it leaves behind, and
decides whether one run is complete enough to generate documentation from.
Nothing here opens a QEMU monitor.

``inventory.json`` lists every choice the native installer offers. A choice or
screenshot the harness cannot produce yet carries a ``gap`` and keeps the
verdict red; it is never skipped.

After the behave run::

    python3 -m tests.server_installer.evidence <results dir>

writes ``server-installer-evidence.json`` and exits 1 unless the run may be
published.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import zlib
from pathlib import Path
from typing import Any

from tests.shared.qemu_screendump import _ppm_to_png

INVENTORY_PATH = Path(__file__).with_name("inventory.json")
REPO_ROOT = Path(__file__).resolve().parents[2]
HARNESS = "scripts/dogfood-installer.sh"
RUN_RECORD = "server-installer-run.json"
EVIDENCE = "server-installer-evidence.json"
#: Server paths whose local edits would make the recorded commit untrue. Not
#: include/: `just set-version` writes the build's version there.
SERVER_SOURCES = ("elements", "files", "scripts", "patches", "tests/fixtures")
#: Host tuning a caller may set; every other DOGFOOD_* comes from the inventory.
PASSTHROUGH = ("DOGFOOD_PORT", "DOGFOOD_MEM", "DOGFOOD_TIMEOUT")
PROVENANCE_KEYS = ("server_commit", "testsuite_commit", "image_version", "artifacts", "firmware", "qemu")
_ARTIFACT = re.compile(r"bluefin-server(?:-installer|-netboot)?_(\d[^_]*?)(?:\.esp)?\.raw")


def load_inventory(path: Path = INVENTORY_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _output(*argv: str) -> str:
    return subprocess.run(argv, check=True, capture_output=True, text=True).stdout.strip()


# ── Provenance ──────────────────────────────────────────────────────────────


def source_drift(server: Path, inventory: dict[str, Any]) -> list[str]:
    """Reviewed Server files whose content is no longer the reviewed content."""
    drift = []
    for name, blob in inventory["reviewed_sources"].items():
        path = server / name
        if not path.is_file():
            drift.append(f"{name} is gone")
        elif _output("git", "-C", str(server), "hash-object", str(path)) != blob:
            drift.append(f"{name} changed")
    return drift


def _firmware(server: Path) -> dict[str, dict[str, str]]:
    """The firmware files the harness itself would pick, by its own lookup."""
    found = {}
    for lookup in ("ovmf_code", "ovmf_code_insecure", "ovmf_vars"):
        path = Path(_output("bash", "-c", f'. "$1" && {lookup}', "firmware",
                            str(server / "scripts/dogfood-firmware.sh")))
        found[lookup] = {"file": path.name, "sha256": sha256(path)}
    return found


def collect_provenance(server: Path, artifacts: Path) -> dict[str, Any]:
    images = {p: m[1] for p in sorted(artifacts.iterdir()) if (m := _ARTIFACT.fullmatch(p.name))}
    versions = set(images.values())
    if len(versions) != 1:
        raise RuntimeError(f"expected one image version in {artifacts}, found {sorted(versions)}")
    provenance = {
        "server_commit": _output("git", "-C", str(server), "rev-parse", "HEAD"),
        "server_modified": _output(
            "git", "-C", str(server), "status", "--porcelain", "--untracked-files=all", "--", *SERVER_SOURCES
        ).splitlines(),
        "testsuite_commit": _output("git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"),
        "testsuite_modified": _output(
            "git", "-C", str(REPO_ROOT), "status", "--porcelain", "--untracked-files=all", "--",
            "tests/server_installer",
        ).splitlines(),
        "inventory_sha256": sha256(INVENTORY_PATH),
        "image_version": versions.pop(),
        "artifacts": {p.name: sha256(p) for p in images},
        "firmware": _firmware(server),
        "qemu": _output("qemu-system-x86_64", "--version").splitlines()[0],
        "tuning": {k: os.environ[k] for k in PASSTHROUGH if k in os.environ},
    }
    if run_id := os.environ.get("GITHUB_RUN_ID"):
        provenance["run_url"] = (
            f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/"
            f"{os.environ.get('GITHUB_REPOSITORY', '')}/actions/runs/{run_id}"
        )
    return provenance


# ── Running one case ────────────────────────────────────────────────────────


def harness_env(case_env: dict[str, str], state: Path, base: dict[str, str]) -> dict[str, str]:
    """The harness environment: the inventory decides the case, not the caller.

    ``GITHUB_ACTIONS`` is dropped because the diskless case then prints its
    root password in an ``::add-mask::`` line, which would land in our log.
    """
    env = {
        key: value for key, value in base.items()
        if key != "GITHUB_ACTIONS" and (not key.startswith("DOGFOOD_") or key in PASSTHROUGH)
    }
    return {**env, **case_env, "DOGFOOD_STATE": str(state)}


def run_harness(server: Path, artifacts: Path, state: Path, case_env: dict[str, str],
                timeout: int) -> tuple[int, str]:
    """Run the harness once; return its exit status and output.

    ``state`` holds disk images, password hashes and raw logs. It stays on the
    host: only converted checkpoints and the JSON records are for publishing.
    """
    state.parent.mkdir(parents=True, exist_ok=True)
    log = state.with_name(state.name + ".harness.log")
    with log.open("wb") as stream:
        proc = subprocess.Popen(
            [str(server / HARNESS), str(artifacts)], cwd=server,
            env=harness_env(case_env, state, dict(os.environ)),
            stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            status = proc.wait(timeout)
        except BaseException as exc:
            # The script's EXIT trap stops QEMU; the group kill is the backstop.
            proc.terminate()
            try:
                proc.wait(30)
            except subprocess.TimeoutExpired:
                pass
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            if not isinstance(exc, subprocess.TimeoutExpired):
                raise
            status = 124
    return status, log.read_text(encoding="utf-8", errors="replace")


def check_ppm(path: Path) -> None:
    """Refuse a truncated or single-colour framebuffer dump."""
    header = re.match(rb"P6\s(?:#[^\n]*\n)*(\d+)\s+(\d+)\s+255\s", data := path.read_bytes())
    if not header:
        raise ValueError(f"{path.name} is not an 8-bit P6 framebuffer dump")
    pixels = data[header.end():]
    if not pixels or len(pixels) != int(header[1]) * int(header[2]) * 3:
        raise ValueError(f"{path.name} is truncated")
    _refuse_blank(path, pixels)


def _refuse_blank(path: Path, pixels: bytes) -> None:
    if pixels == pixels[:3] * (len(pixels) // 3):
        raise ValueError(f"{path.name} is blank")


def _png_pixels(path: Path) -> bytes:
    """The RGB pixels of an 8-bit PNG with its row filters undone.

    A filtered row holds differences, so only the undone rows can show whether
    a picture is blank.
    """
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"{path.name} is not a PNG")
    chunks: list[tuple[bytes, bytes]] = []
    at = 8
    while not chunks or chunks[-1][0] != b"IEND":
        end = at + 12 + int.from_bytes(data[at:at + 4], "big")
        if end > len(data):
            raise ValueError(f"{path.name} is truncated")
        body = data[at + 4:end - 4]
        if zlib.crc32(body) != int.from_bytes(data[end - 4:end], "big"):
            raise ValueError(f"{path.name} is corrupt: bad checksum")
        chunks.append((body[:4], body[4:]))
        at = end
    if at != len(data):
        raise ValueError(f"{path.name} is corrupt: data after its end")
    kind, header = chunks[0]
    if kind != b"IHDR" or len(header) != 13:
        raise ValueError(f"{path.name} is corrupt: no header")
    width, height, *layout = struct.unpack(">IIBBBBB", header)
    if layout != [8, 2, 0, 0, 0]:
        raise ValueError(f"{path.name} is not an 8-bit RGB PNG without interlacing")
    try:
        rows = zlib.decompress(b"".join(body for kind, body in chunks if kind == b"IDAT"))
    except zlib.error as exc:
        raise ValueError(f"{path.name} is corrupt: {exc}") from exc
    stride = width * 3
    if not width or not height or len(rows) != height * (stride + 1):
        raise ValueError(f"{path.name} is truncated")

    pixels = bytearray()
    above = bytearray(stride)
    for start in range(0, len(rows), stride + 1):
        method = rows[start]
        row = bytearray(rows[start + 1:start + 1 + stride])
        if method > 4:
            raise ValueError(f"{path.name} is corrupt: unknown row filter {method}")
        for i in range(stride if method else 0):
            left, corner = (row[i - 3], above[i - 3]) if i >= 3 else (0, 0)
            up = above[i]
            if method == 1:
                guess = left
            elif method == 2:
                guess = up
            elif method == 3:
                guess = (left + up) // 2
            else:  # Paeth: the nearest neighbour; a tie goes to the earlier one.
                target = left + up - corner
                guess = min((left, up, corner), key=lambda value: abs(target - value))
            row[i] = (row[i] + guess) & 0xFF
        pixels += row
        above = row
    return bytes(pixels)


def check_png(path: Path) -> None:
    """Refuse a PNG that is damaged, single-colour or not 8-bit RGB."""
    _refuse_blank(path, _png_pixels(path))


def capture_checkpoints(inventory: dict[str, Any], case: str, state: Path,
                        results: Path) -> list[dict[str, str]]:
    """Save this case's framebuffer pictures as PNG files in ``results``.

    The inventory names the ``.ppm``. A Server commit that saves PNG files
    itself leaves a ``.png`` of the same name instead.
    """
    captured = []
    for checkpoint in inventory["checkpoints"]:
        if checkpoint["case"] != case or "image" not in checkpoint:
            continue
        source = state / checkpoint["image"]
        target = results / f"server-installer-{checkpoint['id']}.png"
        if source.is_file():
            check_ppm(source)
            _ppm_to_png(str(source), str(target))
        elif (png := source.with_suffix(".png")).is_file():
            check_png(png)
            shutil.copyfile(png, target)
        else:
            raise FileNotFoundError(f"the harness kept neither {source.name} nor {png.name} for {case}")
        captured.append({
            "id": checkpoint["id"], "case": case,
            "image": target.name, "sha256": sha256(target),
        })
    return captured


# ── Verdict ─────────────────────────────────────────────────────────────────


def _scenario_problems(inventory: dict[str, Any], report: list[dict[str, Any]]) -> list[str]:
    statuses: dict[str, list[str]] = {}
    for feature in report:
        for element in feature.get("elements") or []:
            if element.get("type") == "scenario":
                statuses.setdefault(element.get("name", ""), []).append(element.get("status", "unknown"))
    required = [inventory["preflight_scenario"]]
    required += [case["scenario"] for case in inventory["cases"].values()]
    problems = [f"scenario did not run: {name}" for name in required if name not in statuses]
    for name, seen in statuses.items():
        if name not in required:
            problems.append(f"scenario is not in the inventory: {name}")
        if seen != ["passed"]:
            problems.append(f"scenario is not a single pass ({', '.join(seen)}): {name}")
    return problems


def _provenance_problems(inventory: dict[str, Any], run: dict[str, Any]) -> list[str]:
    provenance = run.get("provenance") or {}
    problems = [f"provenance is missing: {key}" for key in PROVENANCE_KEYS if not provenance.get(key)]
    for key in ("server_modified", "testsuite_modified"):
        # Absent is as bad as dirty: nobody checked.
        if provenance.get(key) != []:
            problems.append(f"provenance does not show a clean checkout: {key}")
    if provenance.get("inventory_sha256") != sha256(INVENTORY_PATH):
        problems.append("the run used a different inventory")
    if run.get("end_commits") != [provenance.get("server_commit"), provenance.get("testsuite_commit")]:
        problems.append("a checkout moved during the run")
    fixtures = run.get("cases") or {}
    for case, spec in inventory["cases"].items():
        if fixtures.get(case) != spec["env"]:
            problems.append(f"case has no matching fixture record: {case}")
    return problems


def _image_problem(checkpoint: dict[str, Any], captured: dict[str, dict[str, str]],
                   results: Path) -> str | None:
    if "gap" in checkpoint:
        return checkpoint["gap"]
    record = captured.get(checkpoint["id"])
    if not record or record.get("case") != checkpoint["case"]:
        return "not captured in this run"
    path = results / Path(record["image"]).name
    if not path.is_file():
        return "the picture is missing"
    if sha256(path) != record["sha256"]:
        return "the picture is not the one this run captured"
    return None


def judge(inventory: dict[str, Any], run: dict[str, Any], report: list[dict[str, Any]],
          complete: bool, results: Path) -> dict[str, Any]:
    """Build the evidence document. Anything short of everything is a problem."""
    problems = [] if complete else ["results.json is incomplete"]
    problems += _scenario_problems(inventory, report)
    problems += _provenance_problems(inventory, run)
    gaps = [f"choice not covered: {c['id']}: {c['gap']}" for c in inventory["choices"] if "gap" in c]

    captured = {c["id"]: c for c in run.get("checkpoints") or []}
    steps = []
    for checkpoint in inventory["checkpoints"]:
        problem = _image_problem(checkpoint, captured, results)
        if problem:
            message = f"no screenshot: {checkpoint['id']}: {problem}"
            (gaps if "gap" in checkpoint else problems).append(message)
        steps.append({
            "id": checkpoint["id"],
            "case": checkpoint["case"],
            "scenario": inventory["cases"][checkpoint["case"]]["scenario"],
            "instruction": checkpoint["instruction"],
            "image": None if problem else captured[checkpoint["id"]]["image"],
        })
    return {
        "schema": 1,
        "publishable": not problems and not gaps,
        "problems": problems,
        "gaps": gaps,
        "provenance": run.get("provenance") or {},
        "fixtures": run.get("cases") or {},
        "steps": steps,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Judge one Bluefin Server installer run.")
    parser.add_argument("results_dir", type=Path)
    args = parser.parse_args(argv)
    # Imported here: the behave modules load this file where scripts/ is absent.
    from scripts.e2e_summary import load_report

    results = args.results_dir
    try:
        report, complete = load_report((results / "results.json").read_text(encoding="utf-8"))
    except OSError:
        report, complete = [], False
    try:
        run = json.loads((results / RUN_RECORD).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        run = {}
    evidence = judge(load_inventory(), run, report, complete, results)
    (results / EVIDENCE).write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    for problem in evidence["problems"]:
        print(f"PROBLEM: {problem}")
    for gap in evidence["gaps"]:
        print(f"GAP: {gap}")
    print("publishable" if evidence["publishable"] else "NOT publishable")
    return 0 if evidence["publishable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
