"""Unit tests for tests/chairlift/features/steps/help_maintenance_steps.py.

The AT-SPI tree and the SSH hop are fakes, so these check how the image's
configuration is read and compared, not what a booted image shows.
"""
import json
import sys
import types
from types import SimpleNamespace
from unittest.mock import patch

import pytest


def _import_module():
    behave_stub = types.ModuleType("behave")
    behave_stub.step = lambda *a, **kw: (lambda f: f)
    sys.modules["behave"] = behave_stub
    for key in list(sys.modules):
        if "chairlift.features.steps" in key or key == "steps" or key.startswith("steps."):
            del sys.modules[key]
    import tests.chairlift.features.steps.help_maintenance_steps as m  # noqa: PLC0415
    return m


with patch.dict(sys.modules):
    m = _import_module()
nav = m.nav
base = m.base

# The help_page block of the configuration common ships for Dakota.
CONFIG = """\
maintenance_page:
  reset_group:
    enabled: false

help_page:
  # ChairLift titles these "Visit project website", "Report a problem", and
  # "Browse documentation"; the third key is named chat for compatibility.
  help_resources_group:
    enabled: true
    website: https://projectbluefin.io/
    issues: 'https://issues.projectbluefin.io/'
    chat: https://docs.projectbluefin.io/  # Ask Bluefin
"""


class Node:
    def __init__(self, role, name="", children=()):
        self.roleName = role
        self.name = name
        self.children = list(children)
        self.showing = True
        self.actions = {}
        self.parent = None
        for child in self.children:
            child.parent = self

    def findChildren(self, predicate):
        found = []
        for child in self.children:
            if predicate(child):
                found.append(child)
            found.extend(child.findChildren(predicate))
        return found


def _install(monkeypatch, rows):
    window = Node("frame", "Control Center", [
        Node("list", "Navigation", [Node("list item", "Help", [Node("label", "Help")])]),
        Node("grouping", "Help", [Node("grouping", "Help & Resources", [
            Node("list item", title, [Node("label", title), Node("label", url)]) for title, url in rows
        ])]),
    ])
    app = Node("application", "chairlift", [window])
    monkeypatch.setattr(base, "tree", SimpleNamespace(root=SimpleNamespace(applications=lambda: [app])))


def _ssh(monkeypatch, answer):
    calls = []

    def fake(context, cmd, timeout=60):
        calls.append(cmd)
        return answer

    monkeypatch.setattr(base, "run_ssh", fake)
    return calls


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(base, "sleep", lambda _seconds: None)
    monkeypatch.setattr(nav, "CONTENT_TIMEOUT", 0)


SHIPPED = [("Browse Documentation", "https://projectbluefin.io/"),
           ("Report a Problem", "https://issues.projectbluefin.io/"),
           ("Ask for Help", "https://docs.projectbluefin.io/")]


def test_configured_links_reads_the_three_keys_without_quotes_or_comments():
    assert m.configured_links(CONFIG) == {
        "website": "https://projectbluefin.io/",
        "issues": "https://issues.projectbluefin.io/",
        "chat": "https://docs.projectbluefin.io/",
    }
    assert m.configured_links("website: top-level-is-not-a-link\n") == {}


def test_help_links_match_the_configuration(monkeypatch, capsys):
    _install(monkeypatch, SHIPPED)
    calls = _ssh(monkeypatch, ("file=/usr/share/chairlift/config.yml\n" + CONFIG, 0))
    m.help_links_match_the_configuration(SimpleNamespace())
    assert calls[0].startswith("for f in /etc/chairlift/config.yml /usr/share/chairlift/config.yml;")
    assert "the ones /usr/share/chairlift/config.yml names" in capsys.readouterr().out


def _ssh_dispatching(monkeypatch, config_answer, image_info_answer):
    def fake(context, cmd, timeout=60):
        return (image_info_answer, 0) if "image-info" in cmd else config_answer

    monkeypatch.setattr(base, "run_ssh", fake)


@pytest.mark.parametrize("image_info,issues_row", [
    ('{"image-name": "dakota", "image-ref": "ostree-image-signed:docker://ghcr.io/projectbluefin/dakota:testing"}',
     "https://github.com/projectbluefin/dakota/issues/new/choose"),
    ('{"image-name": "bluefin-lts", "image-ref": "ostree-image-signed:docker://ghcr.io/ublue-os/bluefin-lts:lts"}',
     "https://github.com/ublue-os/bluefin-lts/issues/new/choose"),
    ('{"image-name": "bluefin", "image-ref": "ostree-image-signed:docker://ghcr.io/ublue-os/bluefin:stable"}',
     "https://github.com/ublue-os/bluefin/issues/new/choose"),
    ('{"image-name": "bazzite", "image-ref": "ostree-image-signed:docker://ghcr.io/ublue-os/bazzite:stable"}',
     "https://github.com/ublue-os/bazzite/issues/new/choose"),
    ('{"image-name": "aurora", "image-ref": "ostree-image-signed:docker://ghcr.io/ublue-os/aurora:stable"}',
     "https://issues.projectbluefin.io/"),
    # No descriptor on the guest or non-string fields: ChairLift leaves the configured URL unchanged.
    ("", "https://issues.projectbluefin.io/"),
    ("not json", "https://issues.projectbluefin.io/"),
    ('["dakota"]', "https://issues.projectbluefin.io/"),
    ('{"image-name": ["dakota"], "image-ref": "ostree-image-signed:docker://ghcr.io/projectbluefin/dakota:testing"}',
     "https://issues.projectbluefin.io/"),
    ('{"image-name": "dakota", "image-ref": 123}',
     "https://issues.projectbluefin.io/"),
])
def test_aggregate_issues_link_is_resolved_against_the_image_repo(monkeypatch, image_info, issues_row):
    """ChairLift rewrites the aggregate issues.projectbluefin.io link to the
    booted image's own repository (pageview.ReportIssueURL), classified from
    /usr/share/ublue-os/image-info.json (imageinfo.Variant); the expected row
    must follow suit instead of demanding the configured URL verbatim. A
    missing/unparsable descriptor means no rewrite, as in ChairLift."""
    rows = [SHIPPED[0], ("Report a Problem", issues_row), SHIPPED[2]]
    _install(monkeypatch, rows)
    _ssh_dispatching(
        monkeypatch,
        ("file=/usr/share/chairlift/config.yml\n" + CONFIG, 0),
        image_info,
    )
    m.help_links_match_the_configuration(SimpleNamespace())


def test_non_aggregate_issues_link_is_shown_verbatim():
    """ChairLift's ReportIssueURL only rewrites the aggregate
    issues.projectbluefin.io link; any other configured URL is shown
    verbatim even when the image descriptor names a known variant."""
    dakota = "dakota ostree-image-signed:docker://ghcr.io/projectbluefin/dakota:testing"
    assert m.report_issue_url("https://example.org/report", dakota) == "https://example.org/report"
    assert m.report_issue_url("  https://issues.projectbluefin.io/  ", dakota) == (
        "https://github.com/projectbluefin/dakota/issues/new/choose"
    )


def test_image_haystack_fails_on_ssh_transport_error(monkeypatch):
    def fake(context, cmd, timeout=60):
        return ("", 255) if "image-info" in cmd else ("file=/usr/share/chairlift/config.yml\n" + CONFIG, 0)

    monkeypatch.setattr(base, "run_ssh", fake)
    _install(monkeypatch, SHIPPED)
    with pytest.raises(AssertionError, match="could not read image descriptor"):
        m.help_links_match_the_configuration(SimpleNamespace())


def test_a_link_that_is_not_configured_is_not_expected(monkeypatch):
    _install(monkeypatch, SHIPPED[:2])
    _ssh(monkeypatch, ("file=/etc/chairlift/config.yml\n" + CONFIG.replace("    chat: https://docs.projectbluefin.io/  # Ask Bluefin\n", ""), 0))
    m.help_links_match_the_configuration(SimpleNamespace())


@pytest.mark.parametrize("rows,message", [
    (SHIPPED[:2], "rows .*'Ask for Help'"),
    ([SHIPPED[0], ("Report a Problem", "https://example.org/"), SHIPPED[2]], "row 'Report a Problem' saying"),
])
def test_help_links_disagreeing_with_the_configuration_fail(monkeypatch, rows, message):
    _install(monkeypatch, rows)
    _ssh(monkeypatch, ("file=/usr/share/chairlift/config.yml\n" + CONFIG, 0))
    with pytest.raises(AssertionError, match=message):
        m.help_links_match_the_configuration(SimpleNamespace())


@pytest.mark.parametrize("answer,message", [
    (("file=none", 0), "none of"),
    (("", 255), "could not read"),
    (("file=/usr/share/chairlift/config.yml\nhelp_page: {}", 0), "names no help link"),
])
def test_help_links_fail_closed_on_the_configuration(monkeypatch, answer, message):
    _install(monkeypatch, SHIPPED)
    _ssh(monkeypatch, answer)
    with pytest.raises(AssertionError, match=message):
        m.help_links_match_the_configuration(SimpleNamespace())


def test_no_previous_version(monkeypatch):
    _ssh(monkeypatch, (json.dumps({"status": {"booted": {}, "rollback": None}}), 0))
    m.no_previous_version(SimpleNamespace())
    _ssh(monkeypatch, (json.dumps({"status": {"booted": {}, "rollback": {"image": {}}}}), 0))
    with pytest.raises(AssertionError, match="has a rollback deployment"):
        m.no_previous_version(SimpleNamespace())
