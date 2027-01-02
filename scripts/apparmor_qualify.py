#!/usr/bin/env python3
"""AppArmor qualification helpers for the e2e QEMU guest.

The AppArmor counterpart of ``scripts/selinux_qualify.py``, for images whose
kernel runs AppArmor instead of SELinux:

``expected-mode DEPLOY [--requested MODE]``
    Decide from the image's root filesystem whether AppArmor must enforce. An
    image that ships profiles and ``apparmor.service``, and turns AppArmor on
    through its kernel arguments or its kernel's built-in default, must run
    enforcing; anything else reports ``unsupported``. ``--requested`` takes a
    workflow input: ``enforcing``, ``complain`` or ``unsupported`` override
    the detection, ``auto`` (default) keeps it.

``kernel-args DEPLOY``
    Print the image's own kernel arguments that choose the security module,
    for a boot that bypasses the image's boot loader.

``check-mode EXPECTED --lsm TEXT --enabled TEXT --profiles FILE --allowlist YAML``
    Fail unless the guest's ``/sys/kernel/security/lsm``,
    ``/sys/module/apparmor/parameters/enabled`` and
    ``/sys/kernel/security/apparmor/profiles`` match the expected mode.

``gate LOG --allowlist YAML [--profiles FILE] --json OUT``
    Fail on denials that the allowlist does not name, and on baseline
    profiles that only complain (or, with ``--profiles``, are not loaded).

``canary BEFORE AFTER --allowlist YAML [--diagnostics FILE] --json OUT``
    Prove a deliberately denied operation shows up in the collected log and
    makes ``gate`` fail. ``--diagnostics`` takes ``key=value`` lines from the
    canary run; on failure they say whether it could not run or ran but was
    not collected.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

MODES = ("enforcing", "complain", "unsupported")
CANARY_PROFILE = "testsuite_apparmor_canary"

GUEST_ARCH = "x86_64"
LSM_ARGS = frozenset({"lsm", "security", "apparmor", "selinux"})
EXCLUSIVE_LSMS = frozenset({"selinux", "smack", "apparmor"})

# "kill" blocks like "enforce" and also kills the task.
ENFORCED_MODES = frozenset({"enforce", "kill"})
BLOCKED = frozenset({"DENIED", "KILLED"})
COMPLAINED = "ALLOWED"

# Every field here that a denial carries must be named by the allowlist entry.
MATCH_FIELDS = (
    "namespace", "profile", "operation", "name", "denied_mask", "capname", "family",
    "sock_type", "peer", "bus", "path", "interface", "member", "comm",
)
# These may use "*", which matches within one path component.
GLOB_FIELDS = frozenset({"name", "path", "peer"})
REQUIRED_FIELDS = ("profile", "operation", "reason")
ENTRY_FIELDS = frozenset(MATCH_FIELDS) | {"reason", "upstream_bug"}
# The kernel writes these as bare hex when they hold spaces, quotes or
# control characters.
HEX_FIELDS = frozenset({"namespace", "profile", "name", "peer", "comm"})

_AUDIT_ID = re.compile(r"audit\((\d+\.\d+:\d+)\)")
_RECORD = re.compile(r'\bapparmor="([A-Z]+)"')
_FIELD = re.compile(r'\b([a-z_]+)=("[^"]*"|[^\s"\']+)')
_LOADED = re.compile(r"^(.+) \(([a-z]+)\)$")


# ── expected mode ────────────────────────────────────────────────────────────


def lsm_kernel_args(deploy: Path) -> list[str]:
    """The image's ``kargs.d`` arguments that choose the security module."""
    args: list[str] = []
    for path in sorted((deploy / "usr" / "lib" / "bootc" / "kargs.d").glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        architectures = data.get("match-architectures")
        if architectures is not None and GUEST_ARCH not in architectures:
            continue
        args += [arg for entry in data.get("kargs", []) for arg in entry.split()]
    return [arg for arg in args if arg.partition("=")[0] in LSM_ARGS]


def turns_apparmor_on(deploy: Path) -> bool:
    """Whether the image's kernel would start AppArmor.

    The kernel runs only the first of SELinux, Smack and AppArmor in its
    list. ``lsm=`` replaces the built-in list, and ``security=`` counts only
    without ``lsm=``.
    """
    args = {key: value for key, _, value in (a.partition("=") for a in lsm_kernel_args(deploy))}
    if args.get("apparmor") == "0":
        return False
    if "lsm" not in args and "security" in args:
        return args["security"] == "apparmor"

    configs = [
        p.read_text(encoding="utf-8", errors="replace")
        for p in (deploy / "usr" / "lib" / "modules").glob("*/config")
    ]
    for config in configs or [""]:
        builtin = re.search(r'^CONFIG_LSM="(.*)"$', config, re.MULTILINE)
        order = args.get("lsm", builtin.group(1) if builtin else "")
        absent = {
            name for name in ("selinux", "smack")
            if config and f"CONFIG_SECURITY_{name.upper()}=y" not in config.splitlines()
        }
        if args.get("selinux") == "0":
            absent.add("selinux")
        majors = [n for n in order.split(",") if n in EXCLUSIVE_LSMS and n not in absent]
        if majors[:1] == ["apparmor"]:
            return True
    return False


def expected_mode(deploy: Path, requested: str = "auto") -> tuple[str, str]:
    """Return (mode, source). source is ``image``, ``input``, ``not-enabled`` or ``-``.

    Profiles alone do not count: packages such as LXC install them on images
    whose kernel never loads them. ``not-enabled`` means the image ships
    profiles and the loader but does not turn AppArmor on. ``complain`` is
    never detected, only requested, so an image that ships complaining
    profiles still fails.
    """
    if requested != "auto":
        return requested, "input"
    profiles = deploy / "etc" / "apparmor.d"
    loader = deploy / "usr" / "lib" / "systemd" / "system" / "apparmor.service"
    if loader.is_file() and profiles.is_dir() and any(p.is_file() for p in profiles.iterdir()):
        if turns_apparmor_on(deploy):
            return "enforcing", "image"
        return "unsupported", "not-enabled"
    return "unsupported", "-"


# ── loaded profiles and mode check ───────────────────────────────────────────


def parse_profiles(text: str) -> dict[str, str]:
    """Read ``/sys/kernel/security/apparmor/profiles``: ``name (mode)`` lines."""
    matches = (_LOADED.match(line.strip()) for line in text.splitlines())
    return {match.group(1): match.group(2) for match in matches if match}


def baseline_regressions(
    profiles: dict[str, str], baseline: list[str], allowed: frozenset[str] = ENFORCED_MODES
) -> list[str]:
    return [
        f"{name} is {profiles.get(name, 'not loaded')}"
        for name in baseline
        if profiles.get(name) not in allowed
    ]


def mode_problems(
    expected: str,
    lsm: str,
    enabled: str,
    profiles: dict[str, str],
    baseline: list[str],
    min_enforced: int = 1,
    max_complain: int = 0,
) -> list[str]:
    """Say why the guest does not match ``expected``; empty when it does."""
    enforced = sum(mode in ENFORCED_MODES for mode in profiles.values())
    complain = sum(mode == "complain" for mode in profiles.values())
    if expected == "unsupported":
        if enforced:
            return [f"AppArmor is expected unsupported but the guest enforces {enforced} profile(s)"]
        return []

    problems = []
    if "apparmor" not in lsm.strip().split(","):
        problems.append(
            f"apparmor is missing from /sys/kernel/security/lsm (guest reports '{lsm.strip() or 'nothing'}')"
        )
    if enabled.strip() != "Y":
        problems.append(
            "/sys/module/apparmor/parameters/enabled must be Y "
            f"(guest reports '{enabled.strip() or 'nothing'}')"
        )
    if expected == "complain":
        if not complain:
            problems.append("no loaded profile is in complain mode")
        modes = ENFORCED_MODES | {"complain"}
    else:
        if enforced < min_enforced:
            problems.append(f"{enforced} enforced profile(s), expected at least {min_enforced}")
        if complain > max_complain:
            names = ", ".join(sorted(n for n, mode in profiles.items() if mode == "complain"))
            problems.append(
                f"{complain} profile(s) in complain mode, expected at most {max_complain}: {names}"
            )
        modes = ENFORCED_MODES
    problems += [f"baseline profile {r}" for r in baseline_regressions(profiles, baseline, modes)]
    return problems


# ── denial parsing and gate ──────────────────────────────────────────────────


def _value(key: str, raw: str) -> str:
    if raw.startswith('"'):
        return raw.strip('"')
    if key in HEX_FIELDS and re.fullmatch(r"(?:[0-9A-F]{2})+", raw):
        return bytes.fromhex(raw).decode("utf-8", errors="replace")
    return raw


def parse_records(text: str) -> list[dict]:
    """Return blocked (DENIED) and complain-mode (ALLOWED) records, de-duplicated."""
    records: dict[str, dict] = {}
    for line in text.splitlines():
        match = _RECORD.search(line)
        if not match or match.group(1) not in BLOCKED | {COMPLAINED}:
            continue
        fields = {key: _value(key, raw) for key, raw in _FIELD.findall(line[match.end():])}
        # D-Bus mediation names the same things differently.
        for source, target in (("label", "profile"), ("mask", "denied_mask"), ("peer_label", "peer")):
            fields.setdefault(target, fields.get(source, ""))
        audit_id = _AUDIT_ID.search(line)
        record = {field: fields.get(field, "") for field in MATCH_FIELDS}
        record["audit_id"] = audit_id.group(1) if audit_id else ""
        record["complain"] = match.group(1) == COMPLAINED
        # Records without an audit serial (journald's audit transport under
        # `-o cat`) are keyed by their text, which carries a pid.
        record["key"] = "|".join(
            [record["audit_id"] or line.strip(), match.group(1), *(record[f] for f in MATCH_FIELDS)]
        )
        records.setdefault(record["key"], record)
    return list(records.values())


def load_allowlist(path: Path) -> tuple[list[dict], list[str]]:
    """Return (allowed denials, baseline profile names)."""
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("top level must be a mapping")
    entries = data.get("allowed_denials") or []
    baseline = data.get("baseline_profiles") or []
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise ValueError("allowed_denials must be a list of mappings")
    if not isinstance(baseline, list) or not all(isinstance(n, str) and n for n in baseline):
        raise ValueError("baseline_profiles must be a list of profile names")
    for index, entry in enumerate(entries):
        missing = [key for key in REQUIRED_FIELDS if not str(entry.get(key) or "").strip()]
        if missing:
            raise ValueError(f"allowlist entry {index} is missing {', '.join(missing)}")
        unknown = sorted(str(key) for key in set(entry) - ENTRY_FIELDS)
        if unknown:
            raise ValueError(f"allowlist entry {index} has unknown field {', '.join(unknown)}")
    return entries, baseline


def _field_matches(field: str, wanted: str, actual: str) -> bool:
    if field in GLOB_FIELDS and "*" in wanted:
        pattern = "[^/]*".join(re.escape(part) for part in wanted.split("*"))
        return re.fullmatch(pattern, actual) is not None
    return wanted == actual


def allowed_by(denial: dict, entries: list[dict]) -> dict | None:
    """An entry that leaves out a field the denial carries does not match it."""
    for entry in entries:
        if all(_field_matches(f, str(entry.get(f) or ""), denial[f]) for f in MATCH_FIELDS):
            return entry
    return None


def evaluate(
    text: str, entries: list[dict], baseline: list[str], profiles: dict[str, str] | None = None
) -> dict:
    unexpected, allowed, complain, regressed = [], [], [], []
    for record in parse_records(text):
        # The allowlist excuses denials, never a baseline profile that stopped blocking.
        if record["complain"] and record["profile"] in baseline and not record["namespace"]:
            regressed.append(record)
            continue
        entry = allowed_by(record, entries)
        if entry is not None:
            allowed.append({**record, "reason": entry["reason"]})
        elif record["complain"]:
            complain.append(record)
        else:
            unexpected.append(record)
    unloaded = [] if profiles is None else baseline_regressions(profiles, baseline)
    return {
        "passed": not (unexpected or regressed or unloaded),
        "unexpected": unexpected,
        "allowed": allowed,
        "complain": complain,
        "complain_regressions": regressed,
        "baseline_regressions": unloaded,
    }


def describe(record: dict) -> str:
    return " ".join(f'{field}="{record[field]}"' for field in MATCH_FIELDS if record[field])


# ── canary ───────────────────────────────────────────────────────────────────


def canary_result(
    before: str, after: str, entries: list[dict], baseline: list[str], profile: str = CANARY_PROFILE
) -> dict:
    seen = {r["key"] for r in parse_records(before)}
    new = [r for r in parse_records(after) if r["key"] not in seen and r["profile"] == profile]
    verdict = evaluate(after, entries, baseline)
    return {
        "detected": any(r in verdict["unexpected"] for r in new),
        "canary_denials": new,
        "gate_failed": not verdict["passed"],
    }


def parse_diagnostics(text: str) -> dict[str, str]:
    """Read ``key=value`` lines; anything else is ignored."""
    # Copied from selinux_qualify.py: both run as `python3 -I`, which cannot
    # import a sibling script.
    values: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and re.fullmatch(r"[a-z][a-z0-9_]*", key):
            values[key] = value.strip()
    return values


def canary_failure(result: dict, diagnostics: dict[str, str] | None) -> tuple[str, str]:
    """Return (reason, message) for a canary that did not reach the gate.

    reason is ``complain`` or ``allowlisted`` (collected but did not fail the
    gate), ``not-run``, ``not-collected`` (the collector itself failed), or
    ``unknown`` when the evidence cannot say why.
    """
    denials = result["canary_denials"]
    if denials:
        if all(d["complain"] for d in denials):
            return "complain", (
                f"its profile only complains ({describe(denials[0])}), so the operation was not blocked"
            )
        return "allowlisted", (
            f"its denial was collected but apparmor_allowlist.yaml matches it "
            f"({describe(denials[0])}); an entry that broad hides real denials"
        )
    if diagnostics is None:
        return "unknown", (
            "no canary diagnostics were supplied, so it is unknown whether the canary "
            "ran or its denial was not collected"
        )
    output = f"Output: {diagnostics.get('load_output') or diagnostics.get('canary_output') or diagnostics.get('canary_stderr') or 'no output'}"
    load_rc = diagnostics.get("load_rc", diagnostics.get("profile_load_rc", "0"))
    if load_rc != "0":
        return "not-run", (
            "the canary could not run: its profile did not load "
            f"(apparmor_parser exit {load_rc}). {output}"
        )
    if "canary_rc" not in diagnostics:
        return "not-run", (
            "the canary could not run: the guest returned no canary diagnostics "
            f"(ssh/sudo exit {diagnostics.get('canary_ssh_rc') or '?'})"
        )
    if diagnostics.get("collect_rc", "0") != "0":
        return "not-collected", (
            f"the canary ran but the denial collector failed (exit {diagnostics['collect_rc']})"
        )
    if diagnostics["canary_rc"] == "0":
        return "unknown", (
            f"the canary's operation succeeded, so AppArmor did not block it. {output}"
        )
    return "unknown", (
        f"the canary's operation failed (exit {diagnostics['canary_rc']}) but no denial was "
        "collected, and the exit code does not show whether AppArmor caused it. "
        f"{output}"
    )


# ── CLI ──────────────────────────────────────────────────────────────────────


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _write_json(path: str | None, payload: dict) -> None:
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _check_mode(args: argparse.Namespace, baseline: list[str]) -> int:
    # An unreadable list means "no profiles", which fails unless unsupported.
    profiles = parse_profiles(_read(args.profiles)) if args.profiles.is_file() else {}
    problems = mode_problems(
        args.expected, args.lsm, args.enabled, profiles, baseline,
        args.min_enforced, args.max_complain,
    )
    for problem in problems:
        print(f"::error::AppArmor {args.expected} check: {problem}")
    if problems:
        return 1
    if args.expected == "unsupported":
        print(f"AppArmor unsupported by this image (guest LSMs: {args.lsm.strip() or 'none reported'})")
        return 0
    enforced = sum(mode in ENFORCED_MODES for mode in profiles.values())
    complain = sum(mode == "complain" for mode in profiles.values())
    print(f"AppArmor: {args.expected} ({enforced} enforced, {complain} complain)")
    return 0


def _gate(args: argparse.Namespace, entries: list[dict], baseline: list[str]) -> int:
    profiles = parse_profiles(_read(args.profiles)) if args.profiles else None
    verdict = evaluate(_read(args.log), entries, baseline, profiles)
    _write_json(args.json, verdict)
    for record in verdict["allowed"]:
        print(f"allowlisted: {describe(record)} ({record['reason']})")
    for record in verdict["complain"]:
        print(f"::warning::AppArmor complain-mode record (not blocked): {describe(record)}")
    for record in verdict["unexpected"]:
        print(f"::error::unexpected AppArmor denial: {describe(record)}")
    for record in verdict["complain_regressions"]:
        print(f"::error::baseline profile only complains: {describe(record)}")
    for problem in verdict["baseline_regressions"]:
        print(f"::error::baseline profile {problem}")
    regressions = len(verdict["complain_regressions"]) + len(verdict["baseline_regressions"])
    print(
        f"AppArmor gate: {len(verdict['unexpected'])} unexpected, {len(verdict['allowed'])} "
        f"allowlisted, {len(verdict['complain'])} complain-mode, {regressions} baseline regressions"
    )
    return 0 if verdict["passed"] else 1


def _canary(args: argparse.Namespace, entries: list[dict], baseline: list[str]) -> int:
    diagnostics = None
    if args.diagnostics is not None:
        diagnostics = (
            parse_diagnostics(_read(args.diagnostics)) if args.diagnostics.is_file() else {}
        )
    profile = (diagnostics or {}).get("canary_profile") or CANARY_PROFILE
    result = canary_result(_read(args.before), _read(args.after), entries, baseline, profile)
    result["canary_profile"] = profile
    if diagnostics is not None:
        result["diagnostics"] = diagnostics
    if not result["detected"]:
        result["reason"], message = canary_failure(result, diagnostics)
        _write_json(args.json, result)
        print(
            f"::error::AppArmor canary did not reach the denial gate ({result['reason']}): "
            f"{message}. A clean gate proves nothing until the canary is seen."
        )
        return 1
    result["reason"] = "detected"
    _write_json(args.json, result)
    for record in result["canary_denials"]:
        print(f"canary denial detected: {describe(record)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("expected-mode")
    p.add_argument("deploy", type=Path)
    p.add_argument("--requested", choices=("auto", *MODES), default="auto")

    p = sub.add_parser("kernel-args")
    p.add_argument("deploy", type=Path)

    p = sub.add_parser("check-mode")
    p.add_argument("expected", choices=MODES)
    p.add_argument("--lsm", required=True, help="content of /sys/kernel/security/lsm")
    p.add_argument("--enabled", required=True, help="content of the enabled module parameter")
    p.add_argument("--profiles", type=Path, required=True, help="copy of the loaded-profile list")
    p.add_argument("--allowlist", type=Path, required=True)
    p.add_argument("--min-enforced", type=int, default=1)
    p.add_argument("--max-complain", type=int, default=0)

    p = sub.add_parser("gate")
    p.add_argument("log", type=Path)
    p.add_argument("--allowlist", type=Path, required=True)
    p.add_argument("--profiles", type=Path)
    p.add_argument("--json")

    p = sub.add_parser("canary")
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("--allowlist", type=Path, required=True)
    p.add_argument("--diagnostics", type=Path)
    p.add_argument("--json")

    args = parser.parse_args(argv)

    if args.command == "expected-mode":
        print(" ".join(expected_mode(args.deploy, args.requested)))
        return 0
    if args.command == "kernel-args":
        print(" ".join(lsm_kernel_args(args.deploy)))
        return 0

    try:
        entries, baseline = load_allowlist(args.allowlist)
    except (OSError, ValueError) as exc:
        print(f"::error::invalid AppArmor allowlist: {exc}")
        return 2

    if args.command == "check-mode":
        return _check_mode(args, baseline)
    try:
        return (_gate if args.command == "gate" else _canary)(args, entries, baseline)
    except OSError as exc:
        print(f"::error::cannot read AppArmor evidence: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
