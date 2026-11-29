"""Developer-edition (DX) image detection for the dx suite.

The dx suite validates developer-experience tools (VS Code, devcontainer,
distrobox, Node.js, …) that only exist on a developer-edition image. Those
images name their image component with a ``-dx`` suffix (for example
``bluefin-dx``).  On any other image those scenarios must skip so the suite
stays green instead of failing on tools it was never meant to ship.

The shared image-identity helper ``image_under_test()`` lives in
``tests/shared/image_family.py`` once that module is present (it reads
``BASE_IMAGE`` before ``IMAGE``); this module falls back to its own small copy
so the dx suite works whether or not that module has been merged yet.
"""

from __future__ import annotations

import os

try:  # Prefer the shared helper when the image_family module exists.
    from tests.shared.image_family import image_under_test  # noqa: F401
except ImportError:  # pragma: no cover - exercised only before that module exists

    def image_under_test() -> str:
        """Return the image reference under test.

        Reads ``BASE_IMAGE`` first (the real image when CI wraps it in a
        ``testsuite-e2e`` build) and falls back to ``IMAGE``.
        """
        base = os.environ.get("BASE_IMAGE", "")
        if base:
            return base
        return os.environ.get("IMAGE", "")


def image_name(image: str) -> str:
    """Return just the image name component of a reference.

    Strips the registry path and any ``:tag`` or ``@digest`` suffix, so
    ``ghcr.io/projectbluefin/bluefin-dx:testing`` becomes ``bluefin-dx``.
    """
    return image.split("/")[-1].split(":")[0].split("@")[0]


def is_developer_edition_image(image: str) -> bool:
    """Return True when the image is a developer-edition image.

    Developer-edition images name their image component with a ``-dx`` suffix
    (for example ``bluefin-dx``).  Only the name is checked, so the
    ``projectbluefin`` org in a full URL never causes a false match.
    """
    return image_name(image).endswith("-dx")
