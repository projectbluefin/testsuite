"""Unit tests for tests/shared/image_family.py (#1073)."""
import importlib
from types import SimpleNamespace

import pytest

from tests.shared.image_family import (
    _image_from_os_release,
    image_name,
    image_under_test,
    is_bluefin_image,
    is_composed_common_image,
    is_dakota_family_image,
    is_dakota_image,
    is_utah_image,
)


@pytest.fixture(autouse=True)
def _clear_image_env(monkeypatch):
    monkeypatch.delenv("BASE_IMAGE", raising=False)
    monkeypatch.delenv("IMAGE", raising=False)


@pytest.mark.parametrize(
    "image",
    [
        "ghcr.io/projectbluefin/bluefin:testing",
        "ghcr.io/projectbluefin/bluefin-lts@sha256:abc",
        "ghcr.io/ublue-os/bazzite:stable",
        "ghcr.io/projectbluefin/utah@sha256:abc",
        "ghcr.io/projectbluefin/common:e2e-pr-12-abc",
    ],
)
def test_common_layer_consumers_select_bluefin_scenarios(image):
    assert is_bluefin_image(image)
    assert not is_dakota_image(image)


@pytest.mark.parametrize(
    "image",
    [
        "ghcr.io/projectbluefin/dakota:testing",
        "ghcr.io/common/dakota:testing",
        "ghcr.io/utah/dakota@sha256:abc",
        "ghcr.io/projectbluefin/dakota-common:e2e-pr-1745-abc",
        "ghcr.io/projectbluefin/dakota-common:e2e-main-abc",
    ],
)
def test_org_name_never_selects_a_family(image):
    assert is_dakota_image(image)
    assert not is_bluefin_image(image)


def test_image_name_strips_registry_org_tag_and_digest():
    assert image_name("GHCR.io/ProjectBluefin/Utah:testing@sha256:abc") == "utah"


def test_composed_run_uses_base_image_family(monkeypatch):
    monkeypatch.setenv("BASE_IMAGE", "ghcr.io/projectbluefin/dakota:testing")
    monkeypatch.setenv("IMAGE", "ghcr.io/projectbluefin/testsuite-e2e:run-1")

    image = image_under_test({"image": "ghcr.io/projectbluefin/bluefin:testing"})

    assert image == "ghcr.io/projectbluefin/dakota:testing"


def test_image_then_userdata_are_fallbacks(monkeypatch):
    assert image_under_test({"image": "ghcr.io/projectbluefin/utah:testing"}) == (
        "ghcr.io/projectbluefin/utah:testing"
    )
    monkeypatch.setenv("IMAGE", "ghcr.io/projectbluefin/bluefin:testing")
    assert image_under_test({"image": "ghcr.io/projectbluefin/utah:testing"}) == (
        "ghcr.io/projectbluefin/bluefin:testing"
    )
    assert image_under_test() == "ghcr.io/projectbluefin/bluefin:testing"


def _smoke_detect(userdata):
    from tests.unit.test_smoke_environment import _setup_stubs

    _setup_stubs()
    env = importlib.import_module("tests.smoke.features.environment")
    context = SimpleNamespace(config=SimpleNamespace(userdata=userdata))
    env._detect_image_family(context)
    return context


def test_smoke_composed_run_keeps_dakota_family(monkeypatch):
    monkeypatch.setenv("BASE_IMAGE", "ghcr.io/projectbluefin/dakota:testing")
    monkeypatch.setenv("IMAGE", "ghcr.io/projectbluefin/testsuite-e2e:run-1")

    context = _smoke_detect({})

    assert context.is_dakota_image is True
    assert context.is_bluefin_image is False


def test_smoke_reads_image_from_behave_userdata(monkeypatch):
    context = _smoke_detect({"image": "ghcr.io/projectbluefin/utah@sha256:abc"})

    assert context.is_bluefin_image is True
    assert context.is_dakota_image is False
    assert context.is_dakota_family_image is True


def test_smoke_defaults_to_bluefin_when_no_image_is_known():
    context = _smoke_detect({})

    assert context.is_bluefin_image is True
    assert context.is_dakota_image is False
    assert context.is_dakota_family_image is False


@pytest.mark.parametrize(
    ("image", "expected"),
    [
        ("ghcr.io/projectbluefin/utah@sha256:abc", True),
        ("ghcr.io/projectbluefin/utah:testing", True),
        ("ghcr.io/projectbluefin/bluefin:testing", False),
        ("ghcr.io/utah/bluefin:testing", False),
        ("", False),
    ],
)
def test_is_utah_image_matches_image_name_only(image, expected):
    assert is_utah_image(image) is expected


@pytest.mark.parametrize(
    ("image", "expected"),
    [
        ("ghcr.io/projectbluefin/dakota:testing", True),
        ("ghcr.io/projectbluefin/utah@sha256:abc", True),
        ("ghcr.io/projectbluefin/utah-nvidia-gaming:testing", True),
        ("ghcr.io/projectbluefin/bluefin:testing", False),
        ("ghcr.io/ublue-os/bazzite:stable", False),
        ("ghcr.io/projectbluefin/common:e2e-pr-12-abc", False),
        ("ghcr.io/dakota/bluefin:testing", False),
        ("", False),
    ],
)
def test_dakota_family_follows_dakota_defaults_by_image_name(image, expected):
    assert is_dakota_family_image(image) is expected


@pytest.mark.parametrize(
    ("image", "expected"),
    [
        ("ghcr.io/projectbluefin/dakota-common:e2e-pr-1745-abc", True),
        ("ghcr.io/projectbluefin/dakota-common:e2e-main-abc", True),
        ("ghcr.io/projectbluefin/common:e2e-pr-12-abc", True),
        ("ghcr.io/projectbluefin/dakota-e2e:e2e-main-5a3a2e2", True),
        ("ghcr.io/projectbluefin/dakota-e2e@sha256:abc", True),
        ("ghcr.io/projectbluefin/testsuite-e2e:run-1", False),
        ("ghcr.io/projectbluefin/dakota:testing", False),
        ("ghcr.io/projectbluefin/utah@sha256:abc", False),
        ("ghcr.io/projectbluefin/bluefin:testing", False),
        ("ghcr.io/common/dakota:testing", False),
        ("", False),
    ],
)
def test_composed_common_image_matches_the_candidate_name_only(image, expected):
    """Common's composed image overlays Common's files on its base image (#1404)."""
    assert is_composed_common_image(image) is expected


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ('ID="bluefin-dakota"\nIMAGE_ID="dakota-nvidia"\nIMAGE_NAME="dakota-nvidia"\n', "dakota-nvidia"),
        ('ID="bluefin-dakota"\nIMAGE_NAME="dakota"\n', "dakota"),
        ("ID='bluefin-dakota'\n", "bluefin-dakota"),
        ("# comment\nNAME=Bluefin\n", ""),
    ],
)
def test_image_from_os_release_prefers_image_id_then_name_then_id(tmp_path, content, expected):
    os_release = tmp_path / "os-release"
    os_release.write_text(content, encoding="utf-8")
    assert _image_from_os_release(str(os_release)) == expected


def test_image_from_os_release_missing_file_returns_empty(tmp_path):
    assert _image_from_os_release(str(tmp_path / "missing")) == ""


def test_image_under_test_falls_back_to_os_release_only_in_bootc_container(monkeypatch):
    monkeypatch.setattr("tests.shared.image_family.in_container_lane", lambda: True)
    monkeypatch.setattr("os.path.isfile", lambda path: path == "/usr/bin/bootc")
    monkeypatch.setattr("tests.shared.image_family._image_from_os_release", lambda: "dakota")
    assert image_under_test() == "dakota"

    # Explicit env var still takes precedence over os-release.
    monkeypatch.setenv("IMAGE", "ghcr.io/projectbluefin/utah:testing")
    assert image_under_test() == "ghcr.io/projectbluefin/utah:testing"


def test_image_under_test_ignores_os_release_outside_bootc_container(monkeypatch):
    monkeypatch.setattr("tests.shared.image_family.in_container_lane", lambda: True)
    monkeypatch.setattr("os.path.isfile", lambda path: False)
    monkeypatch.setattr("tests.shared.image_family._image_from_os_release", lambda: "fedora")
    assert image_under_test() == ""

    monkeypatch.setattr("tests.shared.image_family.in_container_lane", lambda: False)
    monkeypatch.setattr("os.path.isfile", lambda path: path == "/usr/bin/bootc")
    assert image_under_test() == ""
