"""Unit tests for tests/shared/headless_input.py."""

import sys
import types
from unittest.mock import MagicMock

import pytest

from tests.shared import headless_input as hi


@pytest.mark.parametrize(
    ("combo", "expected"),
    [
        ("<Ctrl><Q>", "<Control>q"),
        ("<LEFTCTRL><Q>", "<Control>q"),
        ("<Control><Shift>n", "<Control><Shift>n"),
        ("<Control>f", "<Control>f"),
        ("<Alt><F4>", "<Alt>F4"),
        ("<Alt>Left", "<Alt>Left"),
        ("<Ctrl><N>", "<Control>n"),
        ("<Ctrl><S>", "<Control>s"),
    ],
)
def test_normalize_rawinput_combo(combo, expected):
    assert hi.normalize_rawinput_combo(combo) == expected


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("enter", "Return"),
        ("Return", "Return"),
        ("ESC", "Escape"),
        ("escape", "Escape"),
        ("tab", "Tab"),
        ("backspace", "BackSpace"),
        ("space", "space"),
        ("F4", "F4"),
    ],
)
def test_normalize_rawinput_key(key, expected):
    assert hi.normalize_rawinput_key(key) == expected


def test_rawinput_helpers_noop_outside_container_lane(monkeypatch):
    monkeypatch.setattr(hi, "in_container_lane", lambda: False)
    assert hi.rawinput_type_text("abc") is False
    assert hi.rawinput_press_key("ESC") is False
    assert hi.rawinput_key_combo("<Ctrl><Q>") is False


def test_rawinput_helpers_route_in_container_lane(monkeypatch):
    stub = types.ModuleType("dogtail.rawinput")
    stub.typeText = MagicMock()
    stub.pressKey = MagicMock()
    stub.keyCombo = MagicMock()
    monkeypatch.setitem(sys.modules, "dogtail.rawinput", stub)
    monkeypatch.setattr(hi, "in_container_lane", lambda: True)

    assert hi.rawinput_type_text("hello") is True
    assert hi.rawinput_press_key("ESC") is True
    assert hi.rawinput_key_combo("<Ctrl><Q>") is True

    stub.typeText.assert_called_once_with("hello")
    stub.pressKey.assert_called_once_with("Escape")
    stub.keyCombo.assert_called_once_with("<Control>q")
