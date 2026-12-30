---
name: cross-image-tag-skipping-bluefin-on-non-bluefin-images
description: "Deep dive: Cross-image tag skipping: @bluefin on non-bluefin images"
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Cross Image Tag Skipping Bluefin On Non Bluefin Images

## Cross-image tag skipping: @bluefin on non-bluefin images

The smoke suite skips scenarios tagged `@bluefin` unless the image under test
ships Bluefin's common desktop layer. The common suite also runs its shared
`@bluefin` contract scenarios on Dakota, while `@bluefin_classic` marks
assertions that still require Bluefin-classic defaults. Both environments use
`tests/shared/image_family.py`.

Read `BASE_IMAGE` before `IMAGE`: composed runs replace `IMAGE` with
`ghcr.io/<owner>/testsuite-e2e:run-<id>`, which carries no family. Match only
the image-name component, not the org: `projectbluefin` contains `bluefin`, so a
URL-wide check would select Bluefin scenarios on Dakota.

Bluefin-family names are `bluefin`, `bazzite`, `utah`, and `common`. Common's PR
and post-merge E2E image is named `dakota-e2e` (`dakota-common` before that,
and `common` before projectbluefin/testsuite#1262), and it overlays Common's `shared` and `bluefin`
trees onto its base image. Utah is Bluefin built on Fedora Hummingbird. Dakota
remains separate and selects `@dakota_only` scenarios. Use `@bluefin_classic`
for a common-suite assertion that Dakota deliberately does not ship, such as a
Bluefin-only MIME handler or ujust recipe.

## Composed candidates replace the base image's files

A composed candidate is not the shipped image, even though `/etc/os-release`
still reports the base image's `IMAGE_ID`. Common's PR and post-merge E2E copy
Common's own `system_files` over `dakota:testing`, so Common's versions of the
files win: for example its `uupd.timer` fires at `00,06,12,18:00` while Utah
ships a 04:00 timer (projectbluefin/testsuite#1404). Dakota ships Common's
timer since projectbluefin/dakota#2002 (projectbluefin/testsuite#1551,
projectbluefin/testsuite#1557).

Scenarios that assert the distro's own files carry `@skip_common_composed`.
`is_composed_common_image()` in `tests/shared/image_family.py` matches the image
name `common`, the exact name `dakota-e2e`, or any `*-common` name, so both
`uupd.timer` schedule checks (`tests/common/features/common_updates.feature`
and `tests/smoke/features/system_health.feature`) still run on `dakota:testing`
and `utah:testing` but skip on `dakota-e2e:e2e-*` and `dakota-common:e2e-*`. Update
both files together whenever a distro's `uupd.timer` schedule changes. The match
is exact rather than `*-e2e` because `testsuite-e2e:run-*` is testsuite's own
composed ref. Use it for file assertions the candidate overlay owns; do not
widen it to behaviour that Common also ships, such as `uupd.service`'s
distrobox module check.

Assert a uupd setting through `uupd config-dump` (uupd 1.4.0 and later, no root
needed), not by reading `/etc/uupd/config.json`. The file only overrides: a key
it omits keeps uupd's built-in default, and `checks.hardware.enable` defaults to
`true`. Common's config has no `checks` key, and Dakota ships Common's config
since projectbluefin/dakota#2002, so a file read reports the hardware checks
off while uupd runs them (projectbluefin/testsuite#1550). The effective value is
the same on the composed candidate, so that scenario needs no
`@skip_common_composed`.

Desktop defaults split differently from the common layer. The Dakota family
(`dakota`, `utah`; `is_dakota_family_image()`) follows Dakota's desktop
defaults, including its ten default-enabled GNOME Shell extensions
(projectbluefin/utah#1252). In the smoke suite, `@dakota_family` selects those
scenarios (the default-enabled half of `dakota_extensions.feature`), and
`@bluefin_classic` skips scenarios that assert Bluefin-classic defaults, such as
`bluefin_new_extensions.feature` and `copyous_stress.feature`. Utah keeps
running every other `@bluefin` scenario. To assert something only Utah ships, tag
the scenario `@bluefin` inside a `@dakota_family` feature: Dakota skips it and
Utah runs it (`dakota_extension_set.feature`). When a Bluefin scenario asserts an
extension is *enabled* by default, check Dakota's
`disable-ext-validator.bst`; if the extension is not in it, tag the scenario
`@bluefin_classic`.

The family covers desktop defaults only, not which apps are installed. Utah
ships Ptyxis and Dakota does not, so gate an app's absence on
`is_dakota_image()`, never on `is_dakota_family_image()`.

The smoke suite runs inside the GUI runner container, so it only sees
`BASE_IMAGE` if `e2e.yml` passes it into that container (`-e BASE_IMAGE` and
`-D image=`). Without them, composed smoke runs still report the run-scoped ref
and skip every `@bluefin`, `@dakota_only` and `@dakota_family` scenario.
