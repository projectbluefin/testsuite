"""Behave steps driving the guest HTTPS price fixtures and SJC Gold price assertions (#1497).

Fixture control talks to ``https://price-fixture.test`` through the guest's
system trust store and ``/etc/hosts`` routing via ``tests.shared.price_fixtures``
(no CA or address overrides in the guest). SJC Gold actor assertions live here
alongside the shared fixture steps to keep fixture-driven price checks modular
and avoid cross-importing sibling step files.
"""
from __future__ import annotations

import json
import time

from behave import given, then, when

from tests.shared import price_fixtures

# Source: sjc-gold-binhnguyensoft.com at 1588c7683d113e42d2f36a69165a9bacd6b1d95b
# (extension.js). Only public Clutter/St actor APIs are inspected.
_SJC_CARD_PROBE = """
    const hasClass = (actor, name) =>
        (actor.get_style_class_name?.() ?? '').split(/\\s+/).includes(name);
    const descendants = root => {
        const result = [];
        const visit = actor => {
            result.push(actor);
            for (const child of actor.get_children())
                visit(child);
        };
        if (root)
            visit(root);
        return result;
    };
    const rendered = actor => {
        if (!actor || !actor.is_visible() || !actor.is_mapped() ||
            !actor.has_allocation() || actor.get_paint_opacity() === 0)
            return false;
        const [width, height] = actor.get_transformed_size();
        return width > 0 && height > 0;
    };
    const cards = descendants(global.stage).filter(a => hasClass(a, 'sjc-card'));
    const card = cards.length === 1 ? cards[0] : null;
    const widget = card?.get_parent();
    const cardRendered = rendered(card) && rendered(widget);
"""


def _sjc_expression(body: str) -> str:
    return "(() => {" + _SJC_CARD_PROBE + body + "})()"


def _select_price_fixture(
    context,
    scenario: str,
    *,
    health_fn=price_fixtures.health,
    select_fn=price_fixtures.select_scenario,
    clear_fn=price_fixtures.clear_scenario,
) -> dict:
    if not getattr(context, "_price_fixture_cleanup_registered", False):
        health_fn()
        context.extension_cleanups.append((clear_fn, ()))
        context._price_fixture_cleanup_registered = True
    result = select_fn(scenario)
    context.price_fixture_scenario = scenario
    return result


def _wait_for_served_requests(
    expected: list[tuple[str, str, int]],
    *,
    timeout: float = 5.0,
    poll_interval: float = 0.05,
    get_requests=price_fixtures.served_requests,
) -> list[dict]:
    """Wait briefly for the fixture server thread to finish logging served requests."""
    want = [(host, path, "served", status) for host, path, status in expected]
    deadline = time.monotonic() + timeout
    last_actual: list[tuple] = []
    while True:
        served = get_requests()
        last_actual = [
            (r.get("host"), r.get("path"), r.get("outcome"), r.get("status"))
            for r in served
        ]
        if last_actual == want:
            return served
        has_pending = any(r.get("outcome") == "pending" for r in served)
        if time.monotonic() >= deadline or (not has_pending and len(last_actual) >= len(want)):
            raise AssertionError(
                f"Price fixture requests mismatch: expected {want!r}, got {last_actual!r}"
            )
        time.sleep(poll_interval)


def _wait_for_pending_request(
    host: str,
    path: str,
    *,
    timeout: float = 15.0,
    poll_interval: float = 0.05,
    get_requests=price_fixtures.served_requests,
) -> dict:
    """Wait until the fixture server logs an in-flight request for ``host``/``path``."""
    deadline = time.monotonic() + timeout
    last_requests: list[dict] = []
    while True:
        last_requests = get_requests()
        matches = [
            r for r in last_requests
            if r.get("host") == host and r.get("path") == path
        ]
        for entry in matches:
            if entry.get("outcome") == "pending":
                return entry
        if matches:
            raise AssertionError(
                f"Expected a pending request for https://{host}{path}, "
                f"but matching requests already finished: {matches!r}"
            )
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"Timed out after {timeout}s waiting for pending request to "
                f"https://{host}{path}; observed requests: {last_requests!r}"
            )
        time.sleep(poll_interval)


def _wait_for_request_outcome(
    host: str,
    path: str,
    expected_outcome: str,
    max_duration: float,
    *,
    timeout: float | None = None,
    poll_interval: float = 0.05,
    get_requests=price_fixtures.served_requests,
) -> dict:
    """Wait until the matching request finishes and assert its outcome and duration."""
    poll_timeout = float(timeout) if timeout is not None else float(max_duration) + 2.0
    deadline = time.monotonic() + poll_timeout
    last_matches: list[dict] = []
    while True:
        served = get_requests()
        last_matches = [
            r for r in served
            if r.get("host") == host and r.get("path") == path
        ]
        finished = [r for r in last_matches if r.get("outcome") != "pending"]
        if finished:
            entry = finished[-1]
            if entry.get("outcome") != expected_outcome:
                raise AssertionError(
                    f"Expected outcome {expected_outcome!r} for https://{host}{path}, "
                    f"got {entry!r}"
                )
            if expected_outcome == "client-closed" and entry.get("status") is not None:
                raise AssertionError(
                    f"Cancelled request to https://{host}{path} unexpectedly sent HTTP "
                    f"status {entry.get('status')!r}: {entry!r}"
                )
            received_at = entry.get("received_at")
            finished_at = entry.get("finished_at")
            if received_at is None or finished_at is None:
                raise AssertionError(f"Missing timestamps on request log entry: {entry!r}")
            elapsed = finished_at - received_at
            if elapsed < 0 or elapsed > max_duration:
                raise AssertionError(
                    f"Request to https://{host}{path} finished in {elapsed:.2f}s, "
                    f"exceeding the {max_duration}s cancellation bound: {entry!r}"
                )
            return entry
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"Timed out after {poll_timeout:.1f}s waiting for {expected_outcome!r} on "
                f"https://{host}{path}; matching entries: {last_matches!r}"
            )
        time.sleep(poll_interval)


@given('the price fixture scenario "{scenario}" is selected')
@when('I select the price fixture scenario "{scenario}"')
def select_price_fixture_scenario(context, scenario):
    _select_price_fixture(context, scenario)


@then("the price fixture server served these requests:")
def price_fixture_served_requests(context):
    table = context.table
    assert table is not None and table.headings == ["host", "path", "status"], (
        "Expected 'host', 'path', and 'status' columns for served price fixture requests"
    )
    expected = [(row["host"], row["path"], int(row["status"])) for row in table]
    assert expected, "Provide at least one expected served request"
    _wait_for_served_requests(expected)


@then('the price fixture server receives a pending request for "{host}" "{path}"')
def price_fixture_receives_pending(context, host, path):
    _wait_for_pending_request(host, path)


@then(
    'the price fixture server records "{outcome}" for "{host}" "{path}" '
    "within {max_seconds:d} seconds"
)
def price_fixture_records_outcome(context, outcome, host, path, max_seconds):
    _wait_for_request_outcome(host, path, outcome, max_duration=float(max_seconds))


def _sjc_product_row_expr(title: str) -> str:
    expected_title = json.dumps(title, ensure_ascii=False)
    return _sjc_expression(
        """
        if (!cardRendered)
            return false;
        const rows = descendants(card).filter(a => hasClass(a, 'sjc-product-row'));
        if (rows.length !== 1 || !rendered(rows[0]))
            return false;
        const labels = descendants(rows[0]).filter(a => hasClass(a, 'sjc-product'));
        return labels.length === 2 && labels.every(rendered) &&
            labels[0].text === """ + expected_title + """ &&
            /^Cập nhật: \\d{2}:\\d{2}$/.test(labels[1].text);
        """
    )


def _sjc_prices_expr(buy: str, sell: str) -> str:
    expected = json.dumps([buy, sell], ensure_ascii=False)
    return _sjc_expression(
        """
        if (!cardRendered)
            return null;
        const priceRows = descendants(card).filter(a => hasClass(a, 'sjc-price-row'));
        if (priceRows.length !== 1 || !rendered(priceRows[0]))
            return null;
        const values = descendants(priceRows[0]).filter(a => hasClass(a, 'sjc-price'));
        if (values.length !== 2 || !values.every(rendered))
            return null;
        return [values[0].text, values[1].text];
        """
    ), json.loads(expected)


def _sjc_footer_rows_expr() -> str:
    return _sjc_expression(
        """
        if (!cardRendered)
            return null;
        const footers = descendants(card).filter(a => hasClass(a, 'sjc-footer'));
        if (footers.length !== 1 || !rendered(footers[0]))
            return null;
        const rows = descendants(footers[0]).filter(
            a => hasClass(a, 'sjc-footer-row') && !hasClass(a, 'sjc-market-row')
        );
        return rows.map(row => {
            if (!rendered(row))
                return null;
            const texts = descendants(row).filter(a => hasClass(a, 'sjc-footer-text'));
            if (texts.length !== 2 || !texts.every(rendered))
                return null;
            return [texts[0].text, texts[1].text];
        });
        """
    )


def _sjc_market_row_expr() -> str:
    return _sjc_expression(
        """
        if (!cardRendered)
            return null;
        const rows = descendants(card).filter(a => hasClass(a, 'sjc-market-row'));
        if (rows.length !== 1 || !rendered(rows[0]))
            return null;
        const texts = descendants(rows[0]).filter(a => hasClass(a, 'sjc-footer-text'));
        if (texts.length !== 2 || !texts.every(rendered))
            return null;
        return [texts[0].text, texts[1].text];
        """
    )


def _sjc_no_banner_expr() -> str:
    return _sjc_expression(
        """
        if (!cardRendered)
            return false;
        const banners = descendants(card).filter(
            a => hasClass(a, 'sjc-error-text') || hasClass(a, 'sjc-warning-text')
        );
        return banners.every(banner => !rendered(banner) && (banner.text ?? '') === '');
        """
    )


def _sjc_banner_expr(style_class: str, required_substrings: list[str]) -> str:
    assert style_class in {"sjc-error-text", "sjc-warning-text"}, (
        f"Unsupported SJC Gold banner style class: {style_class!r}"
    )
    other_class = "sjc-warning-text" if style_class == "sjc-error-text" else "sjc-error-text"
    substrings_json = json.dumps(required_substrings, ensure_ascii=False)
    return _sjc_expression(
        f"""
        if (!cardRendered)
            return false;
        const matching = descendants(card).filter(a => hasClass(a, {json.dumps(style_class)}));
        const other = descendants(card).filter(a => hasClass(a, {json.dumps(other_class)}));
        if (matching.length !== 1 || !rendered(matching[0]))
            return false;
        if (other.some(rendered))
            return false;
        const text = matching[0].text ?? '';
        return {substrings_json}.every(part => text.includes(part));
        """
    )


@then('the SJC Gold product title reads "{title}" and the timestamp is updated')
def sjc_product_title_and_timestamp(context, title):
    context.extension.wait_for(_sjc_product_row_expr(title), timeout=20)


@then('the SJC Gold buy price is "{buy}" and sell price is "{sell}"')
def sjc_buy_and_sell_prices(context, buy, sell):
    expr, expected = _sjc_prices_expr(buy, sell)
    context.extension.wait_for(expr, expected=expected, timeout=20)


@then("the SJC Gold footer values are rendered:")
def sjc_footer_values_rendered(context):
    table = context.table
    assert table is not None and table.headings == ["caption", "value"], (
        "SJC Gold footer values require 'caption' and 'value' columns"
    )
    expected = [[row["caption"], row["value"]] for row in table]
    assert expected, "Provide the expected SJC Gold footer rows"
    context.extension.wait_for(_sjc_footer_rows_expr(), expected=expected, timeout=20)


@then('the SJC Gold market row reads "{spot}" and "{usd}"')
def sjc_market_row_rendered(context, spot, usd):
    context.extension.wait_for(_sjc_market_row_expr(), expected=[spot, usd], timeout=20)


@then("the SJC Gold card shows no error or warning banner")
def sjc_no_banner(context):
    context.extension.wait_for(_sjc_no_banner_expr(), timeout=20)


@then('the SJC Gold card shows a "{style_class}" banner containing:')
def sjc_banner_contains(context, style_class):
    table = context.table
    assert table is not None and table.headings == ["text"], (
        "SJC Gold banner assertions require a single 'text' column"
    )
    required = [row["text"] for row in table]
    assert required, "Provide at least one required banner substring"
    context.extension.wait_for(_sjc_banner_expr(style_class, required), timeout=20)
