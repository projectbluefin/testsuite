"""Image-family selection for variant-tagged behave scenarios."""
import os

_BLUEFIN_FAMILY_NAMES = ("bluefin", "bazzite", "utah", "common")
# Images that follow Dakota's desktop defaults, such as its default-enabled
# GNOME Shell extension set (Utah since projectbluefin/utah#1252).
_DAKOTA_FAMILY_NAMES = ("dakota", "utah")


def image_name(image: str) -> str:
    """Return the image-name component, excluding registry, org, tag, and digest."""
    return image.lower().split("/")[-1].split(":")[0].split("@")[0]


def image_under_test(userdata=None) -> str:
    """Return the input image, not a composed run-scoped testsuite image.

    Precedence is BASE_IMAGE, then IMAGE, then ``-D image=`` (userdata), as
    the common suite has always resolved it. This differs from the software
    suite, which checks ``-D image=`` before IMAGE.
    """
    return (
        os.environ.get("BASE_IMAGE")
        or os.environ.get("IMAGE")
        or (userdata or {}).get("image", "")
    )


def is_bluefin_image(image: str) -> bool:
    """Return True for images that ship Bluefin's common desktop layer on a Bluefin base.

    A name containing "dakota" is a Dakota base even when it also carries
    common's "-common" suffix (common's composed candidate is published as
    ``dakota-common:e2e-*``), so it is never Bluefin-family. See
    projectbluefin/common#1741 and projectbluefin/common#1765.
    """
    name = image_name(image)
    if "dakota" in name:
        return False
    return any(family in name for family in _BLUEFIN_FAMILY_NAMES)


def is_dakota_image(image: str) -> bool:
    return "dakota" in image_name(image)


def is_composed_common_image(image: str) -> bool:
    """Return True for projectbluefin/common's composed candidate image.

    Common's PR and post-merge E2E copy their own ``system_files`` over
    ``dakota:testing`` and publish the result as ``dakota-e2e:e2e-*``, so
    Common's files win over the base image's there. Earlier composed names were
    ``dakota-common:e2e-*`` and plain ``common:e2e-*``; all three count. Only
    the image name is matched, since the registry org is always
    ``projectbluefin``. ``dakota-e2e`` is matched exactly rather than as
    ``*-e2e`` so testsuite's own ``testsuite-e2e:run-*`` ref stays False.
    """
    name = image_name(image)
    return name in ("common", "dakota-e2e") or name.endswith("-common")


def is_dakota_family_image(image: str) -> bool:
    """Return True for images that follow Dakota's desktop defaults."""
    name = image_name(image)
    return any(family in name for family in _DAKOTA_FAMILY_NAMES)


def is_utah_image(image: str) -> bool:
    return "utah" in image_name(image)
