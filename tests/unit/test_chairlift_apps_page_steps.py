"""Unit tests for tests/chairlift/features/steps/apps_page_steps.py.

The AT-SPI tree and the SSH hop are fakes, so these check how Homebrew's
answers are read and compared, not what a booted image shows.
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
    import tests.chairlift.features.steps.apps_page_steps as m  # noqa: PLC0415
    return m


with patch.dict(sys.modules):
    m = _import_module()
nav = m.nav
base = m.base


class Node:
    def __init__(self, role, name="", children=(), actions=()):
        self.roleName = role
        self.name = name
        self.children = list(children)
        self.showing = True
        self.actions = {action: object() for action in actions}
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


def _package_row(name, buttons=()):
    return Node("list item", name, [Node("label", name), Node("label", "1.0"),
                                    *(Node("button", b, actions=("click",)) for b in buttons)])


def _install(monkeypatch, casks=("chairlift",), formulae=(("fzf", ("Pin fzf", "Uninstall fzf")),), counts=None):
    casks_count, formulae_count = counts or (len(casks), len(formulae))
    window = Node("frame", "Control Center", [
        Node("list", "Navigation", [Node("list item", "Apps", [Node("label", "Apps")])]),
        Node("grouping", "Apps", [
            Node("grouping", "Installed Apps", [Node("label", "Installed Apps"), Node("label", f"{casks_count} installed"),
                                                *(_package_row(c) for c in casks)]),
            Node("grouping", "Command-Line Tools", [Node("label", "Command-Line Tools"),
                                                    Node("label", f"{formulae_count} installed"),
                                                    *(_package_row(n, b) for n, b in formulae)]),
        ]),
    ])
    app = Node("application", "chairlift", [window])
    monkeypatch.setattr(base, "tree", SimpleNamespace(root=SimpleNamespace(applications=lambda: [app])))


def _ssh(monkeypatch, responses):
    calls = []

    def fake(context, cmd, timeout=60):
        calls.append(cmd)
        for needle, answer in responses.items():
            if needle in cmd:
                return answer
        return "", 0

    monkeypatch.setattr(base, "run_ssh", fake)
    return calls


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(base, "sleep", lambda _seconds: None)
    monkeypatch.setattr(nav, "CONTENT_TIMEOUT", 0)


def _formulae(*entries):
    return json.dumps({"formulae": [
        {"name": name, "pinned": pinned, "installed": [{"installed_on_request": on_request}] if installed else []}
        for name, on_request, pinned, installed in entries
    ], "casks": []}), 0


def test_requested_formulae_keeps_only_those_installed_on_request():
    context = SimpleNamespace()
    with patch.object(base, "run_ssh", lambda c, cmd, timeout=60: _formulae(
        ("fzf", True, False, True), ("gh", True, True, True), ("openssl@3", False, False, True), ("gone", True, False, False),
    )):
        assert m.requested_formulae(context) == {"fzf": False, "gh": True}


@pytest.mark.parametrize("answer,message", [(("boom", 1), r"failed \(rc=1\)"), (("Warning: x", 0), "printed no JSON")])
def test_requested_formulae_fails_closed(monkeypatch, answer, message):
    _ssh(monkeypatch, {"brew info": answer})
    with pytest.raises(AssertionError, match=message):
        m.requested_formulae(SimpleNamespace())


def test_installed_apps_matches_the_caskroom(monkeypatch, capsys):
    _install(monkeypatch, casks=("bluefin-report", "chairlift"))
    calls = _ssh(monkeypatch, {"ls -1 /home/linuxbrew/.linuxbrew/Caskroom": ("chairlift\nbluefin-report\n", 0)})
    m.installed_apps_lists_every_cask(SimpleNamespace())
    assert calls == ["ls -1 /home/linuxbrew/.linuxbrew/Caskroom"]
    assert "lists the casks Homebrew holds: ['bluefin-report', 'chairlift']" in capsys.readouterr().out


@pytest.mark.parametrize("casks,counts,answer", [
    (("chairlift",), None, ("chairlift\nbluefin-report", 0)),
    (("chairlift", "bluefin-report"), None, ("chairlift", 0)),
    (("chairlift",), (2, 1), ("chairlift", 0)),
])
def test_installed_apps_disagreeing_with_the_caskroom_fails(monkeypatch, casks, counts, answer):
    _install(monkeypatch, casks=casks, counts=counts)
    _ssh(monkeypatch, {"Caskroom": answer})
    with pytest.raises(AssertionError, match="group 'Installed Apps' lists"):
        m.installed_apps_lists_every_cask(SimpleNamespace())


@pytest.mark.parametrize("answer,message", [(("", 2), "could not list"), (("", 0), "is empty")])
def test_installed_apps_fails_closed_on_the_caskroom(monkeypatch, answer, message):
    _install(monkeypatch)
    _ssh(monkeypatch, {"Caskroom": answer})
    with pytest.raises(AssertionError, match=message):
        m.installed_apps_lists_every_cask(SimpleNamespace())


def test_command_line_tools_match_and_carry_their_buttons(monkeypatch, capsys):
    _install(monkeypatch, formulae=(("fzf", ("Pin fzf", "Uninstall fzf")), ("gh", ("Unpin gh", "Uninstall gh"))))
    _ssh(monkeypatch, {"brew info": _formulae(("fzf", True, False, True), ("gh", True, True, True),
                                               ("openssl@3", False, False, True))})
    m.command_line_tools_lists_every_requested_formula(SimpleNamespace())
    assert "lists the 2 formulae installed on request: ['fzf', 'gh']" in capsys.readouterr().out


def test_command_line_tools_missing_a_button_or_a_tool_fails(monkeypatch):
    _install(monkeypatch, formulae=(("fzf", ("Pin fzf",)),))
    _ssh(monkeypatch, {"brew info": _formulae(("fzf", True, False, True))})
    with pytest.raises(AssertionError, match=r"miss the buttons \['Uninstall fzf'\]"):
        m.command_line_tools_lists_every_requested_formula(SimpleNamespace())
    _install(monkeypatch)
    _ssh(monkeypatch, {"brew info": _formulae(("fzf", True, False, True), ("gh", True, False, True))})
    with pytest.raises(AssertionError, match="group 'Command-Line Tools' lists"):
        m.command_line_tools_lists_every_requested_formula(SimpleNamespace())


def test_image_ships_the_collection_files(monkeypatch, capsys):
    calls = _ssh(monkeypatch, {"test -f": ("", 0)})
    m.image_ships_the_collection_files(SimpleNamespace(), "fonts, ai-tools")
    assert calls == ["test -f /usr/share/ublue-os/homebrew/fonts.Brewfile && "
                     "test -f /usr/share/ublue-os/homebrew/ai-tools.Brewfile"]
    _ssh(monkeypatch, {"test -f": ("", 1), "ls -1": ("fonts.Brewfile", 0)})
    with pytest.raises(AssertionError, match="holds:\nfonts.Brewfile"):
        m.image_ships_the_collection_files(SimpleNamespace(), "fonts, ai-tools")


# --- One collection installed for real -------------------------------------


FONTS_BREWFILE = """\
tap "colindean/fonts-nonfree", trusted: true

# === Office fonts ===
cask "font-arial"
cask "colindean/fonts-nonfree/font-microsoft-aptos"
flatpak "ai.jan.Jan"
brew "fzf", link: true
"""


def test_parse_collection_entries_keeps_bare_names_in_file_order_and_ignores_taps():
    entries = m.parse_collection_entries(FONTS_BREWFILE, "/fonts.Brewfile")
    assert entries == [
        ("cask", "font-arial"),
        ("cask", "font-microsoft-aptos"),
        ("flatpak", "ai.jan.Jan"),
        ("brew", "fzf"),
    ]


@pytest.mark.parametrize("kind", ["mas", "vscode"])
def test_parse_collection_entries_rejects_kinds_it_cannot_verify(kind):
    with pytest.raises(AssertionError, match=r"cannot verify over SSH"):
        m.parse_collection_entries(f'{kind} "thing"\n', "/fonts.Brewfile")


def test_missing_entries_reads_each_manager_and_fails_closed_on_an_unreadable_listing():
    entries = [("brew", "fzf"), ("cask", "font-arial"), ("flatpak", "ai.jan.Jan")]
    installed = {"brew": {"fzf"}, "cask": {"chairlift"}, "flatpak": None}
    assert m.missing_entries(entries, installed) == [
        "cask font-arial",
        "flatpak ai.jan.Jan (listing flatpaks failed)",
    ]


def test_installed_formulae_includes_dependencies_but_requested_formulae_does_not(monkeypatch):
    _ssh(monkeypatch, {"brew info": _formulae(
        ("fzf", True, False, True), ("openssl@3", False, False, True), ("gone", True, False, False),
    )})
    assert m.installed_formulae(SimpleNamespace()) == {"fzf", "openssl@3"}
    assert m.requested_formulae(SimpleNamespace()) == {"fzf": False}


class _Button:
    def __init__(self, *sensitivities):
        self._sensitivities = list(sensitivities) or [True]
        self.actions = {"click": object()}
        self.pressed = 0

    @property
    def sensitive(self):
        if len(self._sensitivities) > 1:
            return self._sensitivities.pop(0)
        return self._sensitivities[0]

    def do_action_named(self, action):
        self.pressed += 1


def _collection_ssh(monkeypatch, casks=("chairlift",), formulae=(), flatpaks=""):
    return _ssh(monkeypatch, {
        "cat /usr/share/ublue-os/homebrew/fonts.Brewfile": (FONTS_BREWFILE, 0),
        "brew info": _formulae(*formulae),
        "flatpak list": (flatpaks, 0),
        "Caskroom": ("\n".join(casks) + "\n", 0),
    })


def test_install_skips_a_collection_a_retry_already_installed(monkeypatch, capsys):
    _collection_ssh(monkeypatch, casks=("chairlift", "font-arial", "font-microsoft-aptos"),
                    formulae=(("fzf", True, False, True),), flatpaks="ai.jan.Jan\n")
    contacted = []
    monkeypatch.setattr(m.nav, "row_button", lambda *a: contacted.append(a))

    m.install_the_app_collection(SimpleNamespace(), "Fonts", "fonts")

    assert contacted == []
    assert "already installed on this guest; nothing to press" in capsys.readouterr().out


def test_install_selects_all_and_waits_for_the_install_button(monkeypatch, capsys):
    _collection_ssh(monkeypatch)
    select_all = _Button(True)
    install = _Button(True, False, True)
    asked = []

    def row_button(_window, row, button):
        asked.append((row, button))
        return select_all if row == "Fonts" else install

    monkeypatch.setattr(m.nav, "row_button", row_button)
    monkeypatch.setattr(m.base, "_window", lambda: object())
    monkeypatch.setattr(m.base, "sleep", lambda _seconds: None)
    monkeypatch.setattr(m, "INSTALL_START_TIMEOUT", 0)
    monkeypatch.setattr(m, "INSTALL_TIMEOUT", 0)

    m.install_the_app_collection(SimpleNamespace(), "Fonts", "fonts")

    assert asked[0] == ("Fonts", "Select All in Fonts")
    assert set(asked[1:]) == {("Install Selected", "Install")}
    assert select_all.pressed == 1 and install.pressed == 1
    out = capsys.readouterr().out
    assert "CHAIRLIFT apps: Fonts before installing holds 4 entries, 4 missing" in out
    assert "pressed 'Install' in 'Install Selected'" in out


def test_install_fails_and_records_evidence_when_it_never_starts(monkeypatch, tmp_path):
    calls = _collection_ssh(monkeypatch)
    select_all = _Button(True)
    install = _Button(True)  # never goes insensitive, so the run never started

    monkeypatch.setattr(m.nav, "row_button",
                        lambda _window, row, button: select_all if row == "Fonts" else install)
    monkeypatch.setattr(m.base, "_window", lambda: object())
    monkeypatch.setattr(m.base, "sleep", lambda _seconds: None)
    monkeypatch.setattr(m, "INSTALL_START_TIMEOUT", 0)
    context = SimpleNamespace(config=SimpleNamespace(userdata={"results_dir": str(tmp_path)}))

    with pytest.raises(AssertionError, match="the install never started"):
        m.install_the_app_collection(context, "Fonts", "fonts")

    report = tmp_path / "chairlift-collection-install-fonts.txt"
    assert report.exists()
    text = report.read_text()
    assert "missing (4): cask font-arial" in text
    assert "== brew --version" in text and "== network" in text
    # Homebrew on Linux logs under ${XDG_CACHE_HOME:-~/.cache}/Homebrew/Logs;
    # ~/Library/Logs/Homebrew is the macOS path and would collect nothing here.
    assert any("XDG_CACHE_HOME" in call and "/Homebrew/Logs" in call for call in calls)
    assert all("Library/Logs/Homebrew" not in call for call in calls)


def test_install_polls_until_select_all_is_built(monkeypatch, capsys):
    _collection_ssh(monkeypatch)
    select_all = _Button(True)
    install = _Button(True, False, True)
    attempts = {"n": 0}

    def row_button(_window, row, button):
        if row == "Fonts":
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise LookupError("the row has not been built yet")
            return select_all
        return install

    monkeypatch.setattr(m.nav, "row_button", row_button)
    monkeypatch.setattr(m.base, "_window", lambda: object())
    monkeypatch.setattr(m.base, "sleep", lambda _seconds: None)
    monkeypatch.setattr(m, "INSTALL_START_TIMEOUT", 0)
    monkeypatch.setattr(m, "INSTALL_TIMEOUT", 0)

    m.install_the_app_collection(SimpleNamespace(), "Fonts", "fonts")

    assert attempts["n"] == 3
    assert "pressed 'Select All in Fonts'" in capsys.readouterr().out


def test_install_fails_when_select_all_never_becomes_sensitive(monkeypatch, tmp_path):
    _collection_ssh(monkeypatch)
    select_all = _Button(False)
    install = _Button(True)

    monkeypatch.setattr(m.nav, "row_button",
                        lambda _window, row, button: select_all if row == "Fonts" else install)
    monkeypatch.setattr(m.base, "_window", lambda: object())
    monkeypatch.setattr(m.base, "sleep", lambda _seconds: None)
    monkeypatch.setattr(m.base, "ROW_TIMEOUT", 0)
    context = SimpleNamespace(config=SimpleNamespace(userdata={"results_dir": str(tmp_path)}))

    with pytest.raises(AssertionError, match="does not offer every entry as selectable"):
        m.install_the_app_collection(context, "Fonts", "fonts")

    assert (tmp_path / "chairlift-collection-install-fonts.txt").exists()


def test_every_app_must_appear_in_the_guests_homebrew(monkeypatch, tmp_path):
    _collection_ssh(monkeypatch)
    monkeypatch.setattr(m, "INSTALL_VERIFY_TIMEOUT", 0)
    context = SimpleNamespace(config=SimpleNamespace(userdata={"results_dir": str(tmp_path)}))

    with pytest.raises(AssertionError, match=r"fonts' is missing"):
        m.every_app_in_the_collection_is_installed(context, "fonts")

    assert (tmp_path / "chairlift-collection-install-fonts.txt").exists()
