"""Unit tests for tests/shared/dx_image.py (#1401)."""

from __future__ import annotations

from tests.shared import dx_image


# ── image_name ──────────────────────────────────────────────────────────────


def test_image_name_from_bare_name():
    """A bare component is returned unchanged."""
    assert dx_image.image_name("bluefin-dx") == "bluefin-dx"


def test_image_name_strips_registry_path_and_tag():
    """Strips the registry path and ``:tag`` suffix."""
    assert (
        dx_image.image_name("ghcr.io/projectbluefin/bluefin-dx:testing")
        == "bluefin-dx"
    )


def test_image_name_strips_digest():
    """Strips an ``@digest`` suffix as well as the registry path."""
    assert (
        dx_image.image_name("ghcr.io/projectbluefin/dakota@sha256:abc123")
        == "dakota"
    )


# ── is_developer_edition_image ──────────────────────────────────────────────


def test_dakota_is_not_developer_edition():
    """A standard Dakota image is not a developer-edition image."""
    assert dx_image.is_developer_edition_image("ghcr.io/projectbluefin/dakota:testing") is False


def test_utah_is_not_developer_edition():
    """Utah is a standard image, not developer-edition."""
    assert dx_image.is_developer_edition_image("utah") is False


def test_bluefin_dx_is_developer_edition():
    """A ``-dx`` image is a developer-edition image."""
    assert dx_image.is_developer_edition_image("bluefin-dx") is True


def test_bluefin_dx_full_ref_is_developer_edition():
    """The ``-dx`` suffix is matched on the name component of a full ref."""
    assert (
        dx_image.is_developer_edition_image("ghcr.io/projectbluefin/bluefin-dx:testing")
        is True
    )


def test_org_name_does_not_cause_false_match():
    """The ``projectbluefin`` org must not read as a ``-dx`` match."""
    assert dx_image.is_developer_edition_image("ghcr.io/projectbluefin/dakota:testing") is False


# ── image_under_test ────────────────────────────────────────────────────────


def test_image_under_test_falls_back_to_image(monkeypatch):
    """With no BASE_IMAGE, IMAGE is the image under test."""
    monkeypatch.setenv("IMAGE", "testsuite-e2e:run-abc123")
    monkeypatch.delenv("BASE_IMAGE", raising=False)
    assert dx_image.image_under_test() == "testsuite-e2e:run-abc123"


def test_image_under_test_prefers_base_image(monkeypatch):
    """BASE_IMAGE wins over IMAGE (the CI wrapper case)."""
    monkeypatch.setenv("IMAGE", "testsuite-e2e:run-abc123")
    monkeypatch.setenv("BASE_IMAGE", "ghcr.io/projectbluefin/bluefin-dx:testing")
    assert dx_image.image_under_test() == "ghcr.io/projectbluefin/bluefin-dx:testing"


def test_composed_dx_image_is_developer_edition(monkeypatch):
    """A composed ``testsuite-e2e`` IMAGE whose BASE_IMAGE ends in -dx is DX."""
    monkeypatch.setenv("IMAGE", "testsuite-e2e:run-abc123")
    monkeypatch.setenv("BASE_IMAGE", "ghcr.io/projectbluefin/bluefin-dx:testing")
    assert dx_image.is_developer_edition_image(dx_image.image_under_test()) is True


def test_composed_standard_image_is_not_developer_edition(monkeypatch):
    """A composed IMAGE whose BASE_IMAGE is standard is not DX."""
    monkeypatch.setenv("IMAGE", "testsuite-e2e:run-abc123")
    monkeypatch.setenv("BASE_IMAGE", "ghcr.io/projectbluefin/dakota:testing")
    assert dx_image.is_developer_edition_image(dx_image.image_under_test()) is False
