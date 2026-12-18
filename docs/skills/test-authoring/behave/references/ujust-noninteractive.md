---
name: ujust-noninteractive
description: "Which ujust recipes can be driven non-interactively, and why the rest stay @pending."
metadata:
  type: reference
  audience: agents
  maturity: stable
---
# Ujust Noninteractive

## `toggle-updates` was removed with the ChairLift migration (2026-12-06)

`projectbluefin/common#1753` deleted `toggle-updates` (and `powerwash`) from
`system_files/shared/usr/share/ublue-os/just/update.just`; ChairLift owns the
update controls now. Images built from common after that commit do not ship
the recipe, so the shared-recipe scenario in
`tests/smoke/features/ujust_recipes.feature` no longer lists it.

Until the removal the recipe was `toggle-updates ACTION="prompt":` and read
`ACTION` through `{{ ACTION }}` interpolation (shebang recipe bodies receive
parameters only via interpolation, never as positional arguments), so
`ujust toggle-updates enable` / `disable` / `cancel` skipped the `gum choose`
prompt. That entry point was tracked in `projectbluefin/testsuite#499`.

Coverage stays in `tests/common/features/common_ujust.feature` behind
`@requires_toggle_action`: the environment probes for `ACTION_VALUE` in
`ujust --show toggle-updates` and skips when it is absent, which is every
current image. Keep the guard for older images; the probe also avoids a false
pass through the recipe's unpatched `gum choose` branch. Do not add an
unguarded scenario for a recipe the image no longer ships.

## Variant-only recipes

Dakota removed `setup-virtualization` in `projectbluefin/dakota#2139` and
`kargs` in `projectbluefin/dakota#2152`; Utah still ships both. Check each
with `ujust --show` in a Utah-only (`@bluefin`) scenario under the
`@dakota_family` feature, not in the shared recipe list.
For recipe-presence checks, discard the recipe body on stdout but leave
errors on stderr so `VM command return code is "0"` reports why the probe
failed.

## Utah Secure Boot recipes

The status and anti-cheat recipes delegate to `UTAH_SECURE_BOOT`
(`/usr/libexec/utah-secure-boot` by default; runtime helpers on Utah install
under `/usr/libexec/` because image cleanup strips `/var/usrlocal`,
`projectbluefin/utah#1786`). Smoke tests substitute a temporary executable to
check the subcommand without depending on firmware state. Check
`reseal-tpm-unlock` with `ujust --show` only: executing it can change disk
unlock state.

## `toggle-devmode` has no non-interactive entry point (verified 2026-09)

`ujust toggle-devmode`
(`system_files/bluefin/usr/share/ublue-os/just/system.just` in
`projectbluefin/common`) is a `gum`-only interactive recipe: it renders a
`gum style` banner, then drives `gum confirm` / `gum choose` for the stack
picker. There is no argument or flag that selects an action headlessly.

It previously delegated to a Homebrew-installed helper CLI when that binary
was present, and testsuite covered the delegation in
`tests/common/features/common_devmode.feature`. That helper has been
deprecated and removed from every shipped image, so the delegation branch —
and the coverage that exercised it — no longer exist. The feature file, its
presence-probe skip tag in `tests/common/features/environment.py`, and the
`@devmode_cleanup` teardown hook were deleted with it.

`toggle-devmode` therefore sits in the same bucket as any other gum-gated
recipe: do not land a scenario for it until the recipe itself grows a
non-interactive argument, as `toggle-updates` did before upstream removed it.
Re-opening `projectbluefin/testsuite#500` against `projectbluefin/common` is
the correct next step — the gap is a recipe interface gap, not a CI harness
gap.
