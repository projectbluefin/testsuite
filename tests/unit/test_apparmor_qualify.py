"""Unit tests for scripts/apparmor_qualify.py.

Like the SELinux helper, these must fail closed: a guest without AppArmor, a
baseline profile that stopped enforcing, an unexpected denial, or a collection
path that cannot see a deliberate denial must all fail.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts import apparmor_qualify as aq  # noqa: E402

LSM = "lockdown,capability,landlock,yama,apparmor,bpf"
BASELINE = ["dnsmasq", "/usr/bin/lxc-start"]
PROFILES = "dnsmasq (enforce)\ndnsmasq//libvirt_leaseshelper (enforce)\n/usr/bin/lxc-start (enforce)\n"

FILE_FIELDS = (
    'operation="open" class="file" profile="dnsmasq" name="/etc/shadow" pid=812 '
    'comm="dnsmasq" requested_mask="r" denied_mask="r" fsuid=0 ouid=0'
)
KMSG = f'audit: type=1400 audit(1761555000.101:412): apparmor="DENIED" {FILE_FIELDS}'
AUSEARCH = f'type=AVC msg=audit(1761555000.101:412): apparmor="DENIED" {FILE_FIELDS}'
COMPLAIN = KMSG.replace("DENIED", "ALLOWED")
STATUS = (
    'audit: type=1400 audit(1761555001.000:413): apparmor="STATUS" operation="profile_load" '
    'profile="unconfined" name="dnsmasq" pid=500 comm="apparmor_parser"'
)
CAPABILITY = (
    'audit: type=1400 audit(1761555002.000:414): apparmor="DENIED" operation="capable" '
    'class="cap" profile="dnsmasq" pid=812 comm="dnsmasq" capability=12  capname="net_admin"'
)
DBUS = (
    "type=USER_AVC msg=audit(1761555003.000:415): pid=700 uid=81 auid=4294967295 "
    "ses=4294967295 subj=unconfined msg='apparmor=\"DENIED\" operation=\"dbus_method_call\"  "
    'bus="system" path="/org/example" interface="org.example.Foo" member="Bar" mask="send" '
    'name="org.example" pid=812 label="dnsmasq" peer_pid=900 peer_label="unconfined" '
    "exe=\"/usr/bin/dbus-broker\" sauid=81 hostname=? addr=? terminal=?'"
)
CANARY = (
    'audit: type=1400 audit(1761555100.500:900): apparmor="DENIED" operation="open" '
    'class="file" profile="testsuite_apparmor_canary" name="/etc/shadow" pid=1234 comm="cat" '
    'requested_mask="r" denied_mask="r" fsuid=0 ouid=0'
)

ALLOW_SHADOW = {
    "profile": "dnsmasq",
    "operation": "open",
    "name": "/etc/shadow",
    "denied_mask": "r",
    "comm": "dnsmasq",
    "reason": "test fixture",
}
ALLOW_CANARY = {**ALLOW_SHADOW, "profile": "testsuite_apparmor_canary", "comm": "cat"}


def _write(path: Path, text: str) -> str:
    path.write_text(text, encoding="utf-8")
    return str(path)


def _allowlist(tmp_path: Path, entries=(), baseline=BASELINE) -> str:
    data = {"allowed_denials": list(entries), "baseline_profiles": list(baseline)}
    return _write(tmp_path / "allow.yaml", yaml.safe_dump(data))


# ── expected mode ────────────────────────────────────────────────────────────


def _deploy(tmp_path: Path, profile: bool = True, loader: bool = True) -> Path:
    profiles = tmp_path / "etc" / "apparmor.d"
    units = tmp_path / "usr" / "lib" / "systemd" / "system"
    (profiles / "abstractions").mkdir(parents=True)
    units.mkdir(parents=True)
    if profile:
        (profiles / "usr.sbin.dnsmasq").write_text("profile dnsmasq {}\n")
    if loader:
        (units / "apparmor.service").write_text("[Service]\n")
    return tmp_path


def test_image_with_profiles_and_loader_must_enforce(tmp_path, capsys):
    assert aq.main(["expected-mode", str(_deploy(tmp_path))]) == 0
    assert capsys.readouterr().out == "enforcing image\n"


@pytest.mark.parametrize(("profile", "loader"), [(True, False), (False, True)])
def test_image_that_cannot_load_profiles_is_unsupported(tmp_path, profile, loader):
    assert aq.expected_mode(_deploy(tmp_path, profile, loader)) == ("unsupported", "-")


def test_image_without_apparmor_is_unsupported(tmp_path):
    assert aq.expected_mode(tmp_path) == ("unsupported", "-")


@pytest.mark.parametrize("mode", aq.MODES)
def test_requested_mode_overrides_detection(tmp_path, capsys, mode):
    assert aq.main(["expected-mode", str(_deploy(tmp_path)), "--requested", mode]) == 0
    assert capsys.readouterr().out == f"{mode} input\n"


# ── check-mode ───────────────────────────────────────────────────────────────


def _check(tmp_path, expected="enforcing", lsm=LSM, enabled="Y\n", profiles=PROFILES, extra=()):
    return aq.main([
        "check-mode", expected, "--lsm", lsm, "--enabled", enabled,
        "--profiles", _write(tmp_path / "profiles", profiles),
        "--allowlist", _allowlist(tmp_path), *extra,
    ])


def test_check_mode_accepts_enforcing(tmp_path, capsys):
    assert _check(tmp_path) == 0
    assert "3 enforced, 0 complain" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"lsm": "lockdown,capability,selinux"}, "missing from /sys/kernel/security/lsm"),
        ({"lsm": "notapparmor"}, "missing from /sys/kernel/security/lsm"),
        ({"lsm": ""}, "missing from /sys/kernel/security/lsm"),
        ({"enabled": "N\n"}, "must be Y"),
        ({"enabled": ""}, "must be Y"),
        ({"profiles": ""}, "0 enforced profile(s)"),
        ({"profiles": PROFILES.replace("dnsmasq (enforce)", "dnsmasq (complain)", 1)},
         "baseline profile dnsmasq is complain"),
        ({"profiles": PROFILES.replace("dnsmasq (enforce)", "dnsmasq (unconfined)", 1)},
         "baseline profile dnsmasq is unconfined"),
        ({"profiles": "dnsmasq (enforce)\n"}, "baseline profile /usr/bin/lxc-start is not loaded"),
        ({"profiles": PROFILES + "other (complain)\n"}, "expected at most 0: other"),
        ({"extra": ("--min-enforced", "4")}, "expected at least 4"),
    ],
)
def test_check_mode_enforcing_fails_closed(tmp_path, capsys, override, message):
    assert _check(tmp_path, **override) == 1
    out = capsys.readouterr().out
    assert "::error::" in out
    assert message in out


def test_check_mode_missing_profile_list_fails(tmp_path):
    assert aq.main([
        "check-mode", "enforcing", "--lsm", LSM, "--enabled", "Y",
        "--profiles", str(tmp_path / "absent"), "--allowlist", _allowlist(tmp_path, baseline=[]),
    ]) == 1


def test_check_mode_tolerates_a_stated_number_of_complain_profiles(tmp_path):
    profiles = PROFILES + "other (complain)\n"
    assert _check(tmp_path, profiles=profiles, extra=("--max-complain", "1")) == 0


def test_check_mode_kill_counts_as_enforced(tmp_path):
    assert _check(tmp_path, profiles=PROFILES.replace("(enforce)", "(kill)")) == 0


def test_check_mode_complain(tmp_path):
    complaining = PROFILES.replace("dnsmasq (enforce)", "dnsmasq (complain)", 1)
    assert _check(tmp_path, "complain", profiles=complaining) == 0
    assert _check(tmp_path, "complain", profiles=PROFILES) == 1
    assert _check(tmp_path, "complain", profiles="dnsmasq (complain)\n") == 1
    assert _check(tmp_path, "complain", lsm="capability", profiles=complaining) == 1


def test_check_mode_unsupported_is_reported_and_must_be_consistent(tmp_path, capsys):
    assert _check(tmp_path, "unsupported", lsm="capability,selinux", enabled="", profiles="") == 0
    assert "unsupported" in capsys.readouterr().out
    assert _check(tmp_path, "unsupported") == 1


# ── parsing ──────────────────────────────────────────────────────────────────


def test_parse_profiles_keeps_names_with_spaces():
    assert aq.parse_profiles("a b//c d (enforce)\nnoise\n") == {"a b//c d": "enforce"}


def test_same_event_from_two_sinks_counts_once():
    assert len(aq.parse_records(f"{KMSG}\n{AUSEARCH}\n")) == 1


def test_records_without_audit_id_stay_distinct():
    a = f'AVC apparmor="DENIED" {FILE_FIELDS}'
    assert len(aq.parse_records(f"{a}\n{a.replace('pid=812', 'pid=813')}\n")) == 2


def test_status_records_and_selinux_avcs_are_ignored():
    assert aq.parse_records(f"{STATUS}\navc:  denied  {{ read }} for  pid=1\nnoise\n") == []


def test_killed_record_is_a_denial():
    assert aq.parse_records(KMSG.replace("DENIED", "KILLED"))[0]["complain"] is False


def test_hex_encoded_name_is_decoded():
    encoded = "/tmp/a b".encode().hex().upper()
    record = aq.parse_records(KMSG.replace('name="/etc/shadow"', f"name={encoded}"))[0]
    assert record["name"] == "/tmp/a b"


def test_dbus_fields_are_normalised():
    record = aq.parse_records(DBUS)[0]
    assert (record["profile"], record["denied_mask"], record["peer"]) == (
        "dnsmasq", "send", "unconfined")


# ── gate ─────────────────────────────────────────────────────────────────────


def _gate(tmp_path, log, entries=(), extra=()):
    return aq.main([
        "gate", _write(tmp_path / "aa.log", log + "\n"),
        "--allowlist", _allowlist(tmp_path, entries), *extra,
    ])


def test_gate_passes_clean_log(tmp_path):
    assert _gate(tmp_path, STATUS) == 0


def test_gate_fails_on_unexpected_denial(tmp_path, capsys):
    out = tmp_path / "results" / "verdict.json"
    assert _gate(tmp_path, KMSG, extra=("--json", str(out))) == 1
    assert "unexpected AppArmor denial" in capsys.readouterr().out
    verdict = json.loads(out.read_text())
    assert verdict["passed"] is False
    assert verdict["unexpected"][0]["name"] == "/etc/shadow"


def test_gate_accepts_allowlisted_denial(tmp_path, capsys):
    assert _gate(tmp_path, KMSG, [ALLOW_SHADOW]) == 0
    assert "allowlisted" in capsys.readouterr().out


@pytest.mark.parametrize(
    "override",
    [
        {"profile": "avahi-daemon"},
        {"operation": "exec"},
        {"name": "/etc/passwd"},
        {"name": "/*"},
        {"name": None},
        {"denied_mask": "rw"},
        {"denied_mask": None},
        {"comm": "sh"},
        {"comm": None},
        {"peer": "unconfined"},
    ],
)
def test_allowlist_does_not_widen(override):
    assert aq.evaluate(KMSG, [{**ALLOW_SHADOW, **override}], [])["passed"] is False


def test_allowlist_does_not_cover_the_same_profile_in_a_container():
    denial = KMSG.replace("profile=", 'namespace="root//incus-a" profile=')
    assert aq.evaluate(denial, [ALLOW_SHADOW], [])["passed"] is False


def test_allowlist_glob_stays_within_one_path_component():
    entry = {**ALLOW_SHADOW, "name": "/proc/*/status"}
    match = KMSG.replace("/etc/shadow", "/proc/812/status")
    deeper = KMSG.replace("/etc/shadow", "/proc/812/task/812/status")
    assert aq.evaluate(match, [entry], [])["passed"] is True
    assert aq.evaluate(deeper, [entry], [])["passed"] is False


def test_allowlist_matches_capability_by_name():
    entry = {"profile": "dnsmasq", "operation": "capable", "comm": "dnsmasq", "reason": "x"}
    assert aq.evaluate(CAPABILITY, [entry], [])["passed"] is False
    assert aq.evaluate(CAPABILITY, [{**entry, "capname": "net_admin"}], [])["passed"] is True


def test_allowlist_matches_dbus_denial():
    entry = {
        "profile": "dnsmasq", "operation": "dbus_method_call", "bus": "system",
        "path": "/org/example", "interface": "org.example.Foo", "member": "Bar",
        "denied_mask": "send", "name": "org.example", "peer": "unconfined", "reason": "x",
    }
    assert aq.evaluate(DBUS, [entry], [])["passed"] is True
    assert aq.evaluate(DBUS, [{**entry, "member": "Baz"}], [])["passed"] is False


def test_baseline_complain_record_fails_even_when_allowlisted(tmp_path, capsys):
    assert _gate(tmp_path, COMPLAIN, [ALLOW_SHADOW]) == 1
    assert "baseline profile only complains" in capsys.readouterr().out


def test_other_complain_record_is_reported_not_fatal(tmp_path, capsys):
    assert _gate(tmp_path, COMPLAIN.replace('profile="dnsmasq"', 'profile="other"')) == 0
    assert "::warning::" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("profiles", "code"),
    [
        (PROFILES, 0),
        (PROFILES.replace("lxc-start (enforce)", "lxc-start (complain)"), 1),
        ("dnsmasq (enforce)\n", 1),
    ],
)
def test_gate_rechecks_baseline_profiles(tmp_path, profiles, code):
    path = _write(tmp_path / "profiles", profiles)
    assert _gate(tmp_path, STATUS, extra=("--profiles", path)) == code


def test_gate_missing_evidence_fails(tmp_path):
    allow = _allowlist(tmp_path)
    assert aq.main(["gate", str(tmp_path / "absent.log"), "--allowlist", allow]) == 2
    assert _gate(tmp_path, STATUS, extra=("--profiles", str(tmp_path / "absent"))) == 2


@pytest.mark.parametrize(
    "text",
    [
        "allowed_denials: [",
        "- a\n",
        "allowed_denials: [text]\n",
        "baseline_profiles: dnsmasq\n",
        yaml.safe_dump({"allowed_denials": [{**ALLOW_SHADOW, "reason": ""}]}),
        yaml.safe_dump({"allowed_denials": [{**ALLOW_SHADOW, "nmae": "/x"}]}),
    ],
)
def test_invalid_allowlist_is_rejected(tmp_path, capsys, text):
    log = _write(tmp_path / "aa.log", "")
    assert aq.main(["gate", log, "--allowlist", _write(tmp_path / "bad.yaml", text)]) == 2
    assert "invalid AppArmor allowlist" in capsys.readouterr().out


def test_repository_allowlist_is_valid():
    entries, baseline = aq.load_allowlist(ROOT / "apparmor_allowlist.yaml")
    assert baseline
    assert aq.canary_result("", CANARY, entries, baseline)["detected"] is True


# ── canary ───────────────────────────────────────────────────────────────────


def _canary(tmp_path, before, after, entries=(), diagnostics=None):
    out = tmp_path / "canary.json"
    args = [
        "canary", _write(tmp_path / "before.log", before), _write(tmp_path / "after.log", after),
        "--allowlist", _allowlist(tmp_path, entries), "--json", str(out),
    ]
    if diagnostics is not None:
        args += ["--diagnostics", _write(tmp_path / "diag.txt", diagnostics)]
    code = aq.main(args)
    return code, json.loads(out.read_text())


def test_canary_detected_when_new_denial_fails_gate(tmp_path):
    code, payload = _canary(tmp_path, STATUS, f"{STATUS}\n{CANARY}\n")
    assert code == 0
    assert (payload["detected"], payload["gate_failed"], payload["reason"]) == (
        True, True, "detected")


def test_canary_uses_the_profile_named_in_diagnostics(tmp_path):
    after = CANARY.replace("testsuite_apparmor_canary", "probe")
    assert _canary(tmp_path, "", after, diagnostics="canary_profile=probe\n")[0] == 0
    assert _canary(tmp_path, "", after)[0] == 1


def test_canary_ignores_old_and_unrelated_denials(tmp_path):
    assert _canary(tmp_path, CANARY, CANARY)[0] == 1
    assert _canary(tmp_path, "", KMSG)[0] == 1


@pytest.mark.parametrize(
    ("after", "entries", "diagnostics", "reason"),
    [
        (CANARY.replace("DENIED", "ALLOWED"), [], None, "complain"),
        (CANARY, [ALLOW_CANARY], None, "allowlisted"),
        ("", [], None, "unknown"),
        ("", [], "canary_ssh_rc=255\nfree text\n", "not-run"),
        ("", [], "canary_rc=1\nprofile_load_rc=1\n", "not-run"),
        ("", [], "load_rc=1\nload_output=parse error\n", "not-run"),
        ("", [], "load_rc=none\n", "not-run"),
        ("", [], "canary_rc=1\ncollect_rc=1\n", "not-collected"),
        ("", [], "canary_rc=0\ncanary_output=canary\ncollect_rc=0\n", "unknown"),
        ("", [], "canary_rc=1\ncollect_rc=0\n", "unknown"),
    ],
)
def test_canary_failure_names_the_reason(tmp_path, capsys, after, entries, diagnostics, reason):
    code, payload = _canary(tmp_path, "", after, entries, diagnostics)
    assert code == 1
    assert payload["reason"] == reason
    assert f"did not reach the denial gate ({reason})" in capsys.readouterr().out


def test_canary_missing_diagnostics_file_is_not_run(tmp_path, capsys):
    empty = _write(tmp_path / "empty.log", "")
    assert aq.main([
        "canary", empty, empty, "--allowlist", _allowlist(tmp_path),
        "--diagnostics", str(tmp_path / "absent.txt"),
    ]) == 1
    assert "(not-run)" in capsys.readouterr().out
