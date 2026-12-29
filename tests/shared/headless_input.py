"""Headless Wayland keyboard input helpers for container lanes.

Headless mutter (``--headless``) ignores kernel ``/dev/uinput`` events.
``dogtail.rawinput`` routes through ``org.gnome.PonytailDaemon`` ->
``org.gnome.Mutter.RemoteDesktop`` instead, so container lanes route synthetic
typing, key presses, and key combos through it.

No ``@step`` decorators live here so suite ``environment.py`` hooks can import
it safely without registering step definitions.
"""

from __future__ import annotations

import re

from tests.shared.runtime_env import in_container_lane

_RAWINPUT_MODIFIER_MAP = {
    "ctrl": "<Control>",
    "control": "<Control>",
    "leftctrl": "<Control>",
    "rightctrl": "<Control>",
    "alt": "<Alt>",
    "leftalt": "<Alt>",
    "rightalt": "<Alt>",
    "shift": "<Shift>",
    "leftshift": "<Shift>",
    "rightshift": "<Shift>",
    "super": "<Super>",
    "meta": "<Super>",
    "leftmeta": "<Super>",
    "rightmeta": "<Super>",
}

_RAWINPUT_KEY_MAP = {
    "return": "Return",
    "enter": "Return",
    "esc": "Escape",
    "escape": "Escape",
    "tab": "Tab",
    "backspace": "BackSpace",
    "space": "space",
}

_TOKEN_RE = re.compile(r"<([^>]+)>|([^<]+)")


def normalize_rawinput_key(key: str) -> str:
    """Normalize a single key name for ``dogtail.rawinput.pressKey``."""
    raw = str(key)
    return _RAWINPUT_KEY_MAP.get(raw.lower(), raw)


def normalize_rawinput_combo(combo: str) -> str:
    """Normalize a qecore/uinput key combo for ``dogtail.rawinput.keyCombo``.

    ``dogtail.rawinput.keyCombo`` treats an uppercase single-letter keysym like
    ``<Q>`` as Shift+q, so ``<Ctrl><Q>`` would send ``Ctrl+Shift+Q`` instead of
    ``Ctrl+q``. Canonicalize modifiers to ``<Control>``/``<Alt>``/``<Shift>``/
    ``<Super>`` and lowercase single ASCII letter keysyms while preserving
    multi-character keysyms like ``F4`` and ``Left``.
    """
    out: list[str] = []
    for match in _TOKEN_RE.finditer(str(combo)):
        wrapped, bare = match.groups()
        token = wrapped if wrapped is not None else bare
        if not token:
            continue
        mod = _RAWINPUT_MODIFIER_MAP.get(token.lower())
        if wrapped is not None and mod is not None:
            out.append(mod)
        elif len(token) == 1 and token.isascii() and token.isalpha():
            out.append(token.lower())
        else:
            out.append(normalize_rawinput_key(token))
    return "".join(out)


def rawinput_type_text(text: str) -> bool:
    """Type text via ``dogtail.rawinput`` in container lanes."""
    if not in_container_lane():
        return False
    try:
        from dogtail.rawinput import typeText

        typeText(str(text))
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"WARNING: rawinput typeText failed ({exc}); falling back to uinput", flush=True)
        return False


def rawinput_press_key(key: str) -> bool:
    """Press a key via ``dogtail.rawinput`` in container lanes."""
    if not in_container_lane():
        return False
    try:
        from dogtail.rawinput import pressKey

        pressKey(normalize_rawinput_key(key))
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"WARNING: rawinput pressKey failed ({exc}); falling back to uinput", flush=True)
        return False


def rawinput_key_combo(combo: str) -> bool:
    """Send a normalized key combo via ``dogtail.rawinput`` in container lanes."""
    if not in_container_lane():
        return False
    try:
        from dogtail.rawinput import keyCombo

        keyCombo(normalize_rawinput_combo(combo))
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"WARNING: rawinput keyCombo failed ({exc}); falling back to uinput", flush=True)
        return False


def install_container_keyboard_hooks() -> None:
    """Wrap qecore keyboard helpers on both ``common_steps`` and ``utility``."""
    for module_name in ("qecore.common_steps", "qecore.utility"):
        try:
            mod = __import__(module_name, fromlist=["*"])
        except Exception:  # noqa: BLE001
            continue

        if hasattr(mod, "keyboard_character_input"):
            orig_char = mod.keyboard_character_input

            def _char_hook(characters_to_write, _orig=orig_char):
                if rawinput_type_text(characters_to_write):
                    return None
                return _orig(characters_to_write)

            mod.keyboard_character_input = _char_hook

        if hasattr(mod, "keyboard_key_input"):
            orig_key = mod.keyboard_key_input

            def _key_hook(key_to_press, _orig=orig_key):
                if rawinput_press_key(key_to_press):
                    return None
                return _orig(key_to_press)

            mod.keyboard_key_input = _key_hook

        if hasattr(mod, "keyboard_key_combo_input"):
            orig_combo = mod.keyboard_key_combo_input

            def _combo_hook(combo, _orig=orig_combo):
                if rawinput_key_combo(combo):
                    return None
                return _orig(combo)

            mod.keyboard_key_combo_input = _combo_hook
