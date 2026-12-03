"""Unit tests for the fixture-driven SJC Gold and Stock Market scenarios (#1497).

Verifies:
* Every fixture scenario and provider route referenced by ``sjc_gold.feature``
  and ``stock_market.feature`` exists in ``tests/extensions/fixtures/price-scenarios.json``
  and covers success, partial data, failure, and delayed-request cancellation.
* Existing missing-dependency and nonzero-exit fault-injection scenarios stay intact.
* Fixture selection, served-request assertions, pending/client-closed polling,
  Stock Market cache clearing/restoration, and bounded teardown checks behave
  faithfully against a real ``FixtureServer``.
* Embedded GNOME Shell JS actor probes evaluate accurately in Node against
  simulated Clutter/St actor trees.
"""
from __future__ import annotations

import json
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import stage_price_fixtures as staging
from tests.shared import price_fixture_server as srv
from tests.shared import price_fixtures as client

REPO_ROOT = Path(__file__).resolve().parents[2]
FEATURES_DIR = REPO_ROOT / "tests" / "extensions" / "features"
SJC_FEATURE = FEATURES_DIR / "sjc_gold.feature"
STOCK_FEATURE = FEATURES_DIR / "stock_market.feature"


def _import_step_module(module_name: str):
    if "behave" not in sys.modules:
        behave_stub = types.ModuleType("behave")
        noop = lambda *a, **kw: (lambda fn: fn)  # noqa: E731
        behave_stub.given = noop
        behave_stub.when = noop
        behave_stub.then = noop
        behave_stub.step = noop
        sys.modules["behave"] = behave_stub
    sys.modules.pop(module_name, None)
    __import__(module_name)
    return sys.modules[module_name]


def _feature_scenarios(text: str) -> list[str]:
    return re.findall(r'price fixture scenario "([^"]+)"', text)


def _feature_hosts_and_paths(text: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for match in re.finditer(r'for "([^"]+)" "(/[^"]+)"', text):
        found.append((match.group(1), match.group(2)))
    for match in re.finditer(r'records "[^"]+" for "([^"]+)" "(/[^"]+)"', text):
        found.append((match.group(1), match.group(2)))
    for match in re.finditer(r"\|\s*([a-z0-9.-]+)\s*\|\s*(/[^|\s]+)\s*\|\s*\d{3}\s*\|", text):
        found.append((match.group(1), match.group(2)))
    return found


def test_feature_files_cover_every_price_fixture_case_and_valid_routes():
    catalog = srv.parse_catalog(staging.CATALOG.read_bytes())
    all_routes = {url for routes in catalog.values() for url in routes}

    sjc_text = SJC_FEATURE.read_text(encoding="utf-8")
    stock_text = STOCK_FEATURE.read_text(encoding="utf-8")

    sjc_selected = set(_feature_scenarios(sjc_text))
    stock_selected = set(_feature_scenarios(stock_text))

    assert sjc_selected == {
        "sjc-gold/success",
        "sjc-gold/partial",
        "sjc-gold/failure",
        "sjc-gold/delayed",
    }
    assert stock_selected == {
        "stock-market/success",
        "stock-market/partial",
        "stock-market/failure",
        "stock-market/delayed",
    }
    assert sjc_selected <= set(catalog)
    assert stock_selected <= set(catalog)

    for text in (sjc_text, stock_text):
        pairs = _feature_hosts_and_paths(text)
        assert pairs
        for host, path in pairs:
            assert f"https://{host}{path}" in all_routes

    # Existing fault-injection scenarios must remain intact (#1482).
    assert "Missing curl_cffi dependency surfaces an actionable error" in sjc_text
    assert "Stock Market helper nonzero-exit path surfaces a real warning" in stock_text


def test_select_price_fixture_registers_cleanup_once_across_switches():
    steps = _import_step_module("tests.extensions.features.steps.price_fixture_steps")
    events: list[tuple] = []
    context = SimpleNamespace(extension_cleanups=[])

    def health():
        events.append(("health",))
        return {"fixture": srv.FIXTURE_MARKER}

    def select(name):
        events.append(("select", name))
        return {"scenario": name}

    def clear():
        events.append(("clear",))
        return {"scenario": None}

    steps._select_price_fixture(
        context, "stock-market/success", health_fn=health, select_fn=select, clear_fn=clear
    )
    steps._select_price_fixture(
        context, "stock-market/failure", health_fn=health, select_fn=select, clear_fn=clear
    )

    assert events == [
        ("health",),
        ("select", "stock-market/success"),
        ("select", "stock-market/failure"),
    ]
    assert len(context.extension_cleanups) == 1
    assert context.extension_cleanups[0] == (clear, ())
    assert context.price_fixture_scenario == "stock-market/failure"


def test_wait_for_served_requests_accepts_exact_match_and_rejects_mismatch():
    steps = _import_step_module("tests.extensions.features.steps.price_fixture_steps")
    calls = iter([
        [{"host": "sjc.com.vn", "path": "/GoldPrice/Services/PriceService.ashx", "outcome": "pending", "status": None}],
        [{"host": "sjc.com.vn", "path": "/GoldPrice/Services/PriceService.ashx", "outcome": "served", "status": 500}],
    ])
    served = steps._wait_for_served_requests(
        [("sjc.com.vn", "/GoldPrice/Services/PriceService.ashx", 500)],
        timeout=1.0,
        poll_interval=0.0,
        get_requests=lambda: next(calls),
    )
    assert served[0]["status"] == 500

    with pytest.raises(AssertionError, match="Price fixture requests mismatch"):
        steps._wait_for_served_requests(
            [("sjc.com.vn", "/GoldPrice/Services/PriceService.ashx", 200)],
            timeout=0.05,
            poll_interval=0.0,
            get_requests=lambda: [
                {"host": "sjc.com.vn", "path": "/GoldPrice/Services/PriceService.ashx", "outcome": "rejected", "status": 401}
            ],
        )


def test_wait_for_pending_request_fails_fast_when_request_already_finished():
    steps = _import_step_module("tests.extensions.features.steps.price_fixture_steps")
    with pytest.raises(AssertionError, match="already finished"):
        steps._wait_for_pending_request(
            "sjc.com.vn",
            "/GoldPrice/Services/PriceService.ashx",
            timeout=1.0,
            poll_interval=0.0,
            get_requests=lambda: [
                {"host": "sjc.com.vn", "path": "/GoldPrice/Services/PriceService.ashx", "outcome": "served", "status": 200}
            ],
        )


def test_wait_for_request_outcome_rejects_slow_or_wrong_outcome():
    steps = _import_step_module("tests.extensions.features.steps.price_fixture_steps")
    with pytest.raises(AssertionError, match="exceeding the 9.0s cancellation bound"):
        steps._wait_for_request_outcome(
            "sjc.com.vn",
            "/GoldPrice/Services/PriceService.ashx",
            "client-closed",
            max_duration=9.0,
            timeout=0.5,
            poll_interval=0.0,
            get_requests=lambda: [
                {
                    "host": "sjc.com.vn",
                    "path": "/GoldPrice/Services/PriceService.ashx",
                    "outcome": "client-closed",
                    "status": None,
                    "received_at": 100.0,
                    "finished_at": 110.5,
                }
            ],
        )

    with pytest.raises(AssertionError, match="unexpectedly sent HTTP status 200"):
        steps._wait_for_request_outcome(
            "sjc.com.vn",
            "/GoldPrice/Services/PriceService.ashx",
            "client-closed",
            max_duration=9.0,
            timeout=0.5,
            poll_interval=0.0,
            get_requests=lambda: [
                {
                    "host": "sjc.com.vn",
                    "path": "/GoldPrice/Services/PriceService.ashx",
                    "outcome": "client-closed",
                    "status": 200,
                    "received_at": 100.0,
                    "finished_at": 101.0,
                }
            ],
        )


@pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl CLI")
def test_pending_and_client_closed_helpers_against_live_fixture_server(tmp_path):
    steps = _import_step_module("tests.extensions.features.steps.price_fixture_steps")
    out = staging.make_certificates(tmp_path)
    for name, data in out.items():
        (tmp_path / name).write_bytes(data)

    state = srv.load_state(staging.CATALOG)
    ctx = srv.server_context(tmp_path / "server.pem", tmp_path / "server.key")
    httpd = srv.FixtureServer(("127.0.0.1", 0), ctx, state)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        port = httpd.server_address[1]
        ctl = {"connect_to": ("127.0.0.1", port), "cafile": str(tmp_path / "ca.pem")}
        client.select_scenario("sjc-gold/delayed", **ctl)
        get_reqs = lambda: client.served_requests(**ctl)  # noqa: E731

        tls_ctx = ssl.create_default_context(cafile=str(tmp_path / "ca.pem"))
        with socket.create_connection(("127.0.0.1", port)) as raw:
            with tls_ctx.wrap_socket(raw, server_hostname="sjc.com.vn") as tls:
                tls.sendall(
                    b"GET /GoldPrice/Services/PriceService.ashx HTTP/1.1\r\n"
                    b"Host: sjc.com.vn\r\n\r\n"
                )
                pending = steps._wait_for_pending_request(
                    "sjc.com.vn",
                    "/GoldPrice/Services/PriceService.ashx",
                    timeout=5.0,
                    get_requests=get_reqs,
                )
                assert pending["outcome"] == "pending"

        closed = steps._wait_for_request_outcome(
            "sjc.com.vn",
            "/GoldPrice/Services/PriceService.ashx",
            "client-closed",
            max_duration=9.0,
            timeout=5.0,
            get_requests=get_reqs,
        )
        assert closed["outcome"] == "client-closed"
        assert closed["status"] is None
        assert closed["finished_at"] - closed["received_at"] < 5.0
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_stock_cache_clear_and_restore_round_trips(tmp_path):
    stock = _import_step_module("tests.extensions.features.steps.stock_market_steps")
    cache_file = tmp_path / "stock-market@binhnguyensoft.com" / "quotes.json"

    # Case 1: no cache initially; scenario writes one; cleanup removes it.
    ctx1 = SimpleNamespace(extension_cleanups=[])
    stock._clear_stock_cache(ctx1, cache_file)
    assert not cache_file.exists()
    cache_file.parent.mkdir(parents=True)
    cache_file.write_text('{"rows":[]}', encoding="utf-8")
    cb, args = ctx1.extension_cleanups.pop()
    cb(*args)
    assert not cache_file.exists()

    # Case 2: pre-existing cache is restored after scenario ends.
    cache_file.write_bytes(b'{"rows":[{"symbol":"BTC-USD"}]}')
    ctx2 = SimpleNamespace(extension_cleanups=[])
    stock._clear_stock_cache(ctx2, cache_file)
    stock._clear_stock_cache(ctx2, cache_file)
    assert not cache_file.exists()
    assert len(ctx2.extension_cleanups) == 1
    cb, args = ctx2.extension_cleanups.pop()
    cb(*args)
    assert cache_file.read_bytes() == b'{"rows":[{"symbol":"BTC-USD"}]}'


def test_wait_no_stock_owned_processes_polls_until_clean_or_fails():
    stock = _import_step_module("tests.extensions.features.steps.stock_market_steps")
    ctx = SimpleNamespace()
    results = iter([
        [],
        ["42 /usr/bin/curl https://query1.finance.yahoo.com/v7/finance/quote"],
        [],
        [],
    ])
    stock._wait_no_stock_owned_processes(
        ctx, timeout=1.0, poll_interval=0.0, finder=lambda _c, _n: next(results)
    )

    with pytest.raises(AssertionError, match="curl"):
        stock._wait_no_stock_owned_processes(
            ctx,
            timeout=0.05,
            poll_interval=0.0,
            finder=lambda _c, needle: ["99 /usr/bin/curl"] if needle == "/usr/bin/curl" else [],
        )


def _eval_js_with_stage(expression: str, stage_setup_js: str):
    node = shutil.which("node")
    if node is None:
        pytest.skip("JavaScript actor probe verification needs node")
    script = (
        "function makeActor(styleClass, text = '', children = [], opts = {}) {\n"
        "  const actor = {\n"
        "    text,\n"
        "    visible: opts.visible ?? true,\n"
        "    _mapped: opts.mapped ?? true,\n"
        "    _allocated: opts.allocated ?? true,\n"
        "    _opacity: opts.opacity ?? 255,\n"
        "    _size: opts.size ?? [100, 20],\n"
        "    _parent: null,\n"
        "    _children: children,\n"
        "    get_style_class_name: () => styleClass,\n"
        "    get_children: () => actor._children,\n"
        "    get_parent: () => actor._parent,\n"
        "    is_visible: () => actor.visible,\n"
        "    is_mapped: () => actor._mapped,\n"
        "    has_allocation: () => actor._allocated,\n"
        "    get_paint_opacity: () => actor._opacity,\n"
        "    get_transformed_size: () => actor._size,\n"
        "    get_text: () => actor.text,\n"
        "  };\n"
        "  for (const child of children) child._parent = actor;\n"
        "  return actor;\n"
        "}\n"
        + stage_setup_js
        + "\nconst result = " + expression + ";\n"
        "process.stdout.write(JSON.stringify(result));\n"
    )
    proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


def test_sjc_gold_js_probes_match_success_partial_and_failure_actor_trees():
    steps = _import_step_module("tests.extensions.features.steps.price_fixture_steps")

    success_stage = """
    const card = makeActor('sjc-card', '', [
      makeActor('sjc-product-row', '', [
        makeActor('sjc-product', 'Vàng SJC 1L, 10L, 1KG (VND/lượng)'),
        makeActor('sjc-product', 'Cập nhật: 08:30'),
      ]),
      makeActor('sjc-price-row', '', [
        makeActor('sjc-price', '123.450.000'),
        makeActor('sjc-price', '125.670.000'),
      ]),
      makeActor('sjc-footer', '', [
        makeActor('sjc-footer-row', '', [
          makeActor('sjc-footer-text', 'Chênh lệch bán - mua:'),
          makeActor('sjc-footer-text', '2.220.000'),
        ]),
        makeActor('sjc-footer-row', '', [
          makeActor('sjc-footer-text', 'Giá quốc tế quy đổi (chưa thuế phí):'),
          makeActor('sjc-footer-text', '71.923.325'),
        ]),
        makeActor('sjc-footer-row', '', [
          makeActor('sjc-footer-text', 'Chênh lệch giá bán SJC - giá quốc tế:'),
          makeActor('sjc-footer-text', '+53.746.675'),
        ]),
        makeActor('sjc-footer-row sjc-market-row', '', [
          makeActor('sjc-footer-text', 'XAU/USD: 2.345,67'),
          makeActor('sjc-footer-text', 'USD/VND: 25.432'),
        ]),
      ]),
      makeActor('sjc-error-text', '', [], {visible: false}),
    ]);
    const wrapper = makeActor('', '', [card]);
    global.stage = makeActor('', '', [wrapper]);
    """

    assert _eval_js_with_stage(
        steps._sjc_product_row_expr("Vàng SJC 1L, 10L, 1KG (VND/lượng)"), success_stage
    ) is True
    prices_expr, prices_expected = steps._sjc_prices_expr("123.450.000", "125.670.000")
    assert _eval_js_with_stage(prices_expr, success_stage) == prices_expected
    assert _eval_js_with_stage(steps._sjc_footer_rows_expr(), success_stage) == [
        ["Chênh lệch bán - mua:", "2.220.000"],
        ["Giá quốc tế quy đổi (chưa thuế phí):", "71.923.325"],
        ["Chênh lệch giá bán SJC - giá quốc tế:", "+53.746.675"],
    ]
    assert _eval_js_with_stage(steps._sjc_market_row_expr(), success_stage) == [
        "XAU/USD: 2.345,67",
        "USD/VND: 25.432",
    ]
    assert _eval_js_with_stage(steps._sjc_no_banner_expr(), success_stage) is True
    assert _eval_js_with_stage(
        steps._sjc_banner_expr("sjc-warning-text", ["503"]), success_stage
    ) is False

    partial_stage = """
    const card = makeActor('sjc-card', '', [
      makeActor('sjc-warning-text', 'Một phần dữ liệu thị trường lỗi · XAU/USD: HTTP Error 503'),
    ]);
    global.stage = makeActor('', '', [makeActor('', '', [card])]);
    """
    assert _eval_js_with_stage(
        steps._sjc_banner_expr("sjc-warning-text", ["Một phần dữ liệu thị trường lỗi", "XAU/USD", "503"]),
        partial_stage,
    ) is True
    assert _eval_js_with_stage(
        steps._sjc_banner_expr("sjc-error-text", ["503"]), partial_stage
    ) is False
    assert _eval_js_with_stage(steps._sjc_no_banner_expr(), partial_stage) is False


def test_stock_market_js_probes_match_rendered_rows_timestamp_and_banner():
    stock = _import_step_module("tests.extensions.features.steps.stock_market_steps")

    success_stage = """
    const row = (sym, price, chg, pct, dirClass) => makeActor('stocks-row', '', [
      makeActor('stocks-symbol', sym),
      makeActor('stocks-price', price),
      makeActor('stocks-change ' + dirClass, chg),
      makeActor('stocks-pct ' + dirClass, pct),
    ]);
    const card = makeActor('stocks-card', '', [
      makeActor('stocks-title', 'FINANCIAL MARKETS'),
      makeActor('stocks-subtitle', 'Yahoo Finance'),
      makeActor('stocks-subtitle', 'Updated: 08:30'),
      makeActor('stocks-table', '', [
        row('BTC-USD', '12,345.67', '+123.45', '+1.01% ▲', 'stocks-up'),
        row('VCB.VN', '91,200', '-300', '-0.33% ▼', 'stocks-down'),
      ]),
      makeActor('stocks-error', '', [], {visible: false}),
    ]);
    global.stage = makeActor('', '', [card]);
    """
    assert _eval_js_with_stage(stock._rendered_rows_probe(), success_stage) == [[
        {"symbol": "BTC-USD", "price": "12,345.67", "change": "+123.45", "pct": "+1.01% ▲"},
        {"symbol": "VCB.VN", "price": "91,200", "change": "-300", "pct": "-0.33% ▼"},
    ]]
    assert _eval_js_with_stage(stock._updated_timestamp_probe(), success_stage) is True
    assert _eval_js_with_stage(stock._no_error_banner_probe(), success_stage) is True

    outage_stage = """
    const card = makeActor('stocks-card', '', [
      makeActor('stocks-subtitle', 'Updated: --:--'),
      makeActor('stocks-error', 'No Yahoo data yet; retrying automatically.'),
    ]);
    global.stage = makeActor('', '', [card]);
    """
    assert _eval_js_with_stage(stock._updated_timestamp_probe(), outage_stage) is False
    assert _eval_js_with_stage(stock._no_error_banner_probe(), outage_stage) is False
