"""Developer-edition (DX) image detection for the dx suite.

The dx suite validates developer-experience tools (VS Code, devcontainer,
distrobox, Node.js, …) that only exist on a developer-edition image. Those
images name their image component with a ``-dx`` suffix (for example
``bluefin-dx``).  On any other image those scenarios must skip so the suite
stays green instead of failing on tools it was never meant to ship.

The shared image-identity helpers used here live in
``tests/shared/image_family.py``; this module re-exports them and adds the one
DX-specific decision on top.
"""

from __future__ import annotations

from tests.shared.image_family import image_name, image_under_test  # noqa: F401


def is_developer_edition_image(image: str) -> bool:
    """Return True when the image is a developer-edition image.

    Developer-edition images name their image component with a ``-dx`` suffix
    (for example ``bluefin-dx``).  Only the name is checked, so the
    ``projectbluefin`` org in a full URL never causes a false match.
    """
    return image_name(image).endswith("-dx")
