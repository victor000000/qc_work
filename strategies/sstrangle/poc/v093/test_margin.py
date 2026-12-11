from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace as N
from zoneinfo import ZoneInfo

import pytest

from .build_probe import build
from .native import read_orders
from .receipt import checkpoint, liquidations


PLAN = json.loads(Path(__file__).with_name("c0_plan.json").read_text())
NY = ZoneInfo("America/New_York")
UTC_FILL = datetime(2022, 11, 15, 18, 41, tzinfo=timezone.utc)
SYMBOL = "SPXW  221115P03990000"


def native_objects():
    return N(symbol=SYMBOL, quantity=1), N(
        fill_quantity=1, fill_price=40.05, order_id=1014, symbol=SYMBOL, utc_time=UTC_FILL,
    )


@pytest.fixture
def strategy(tmp_path, monkeypatch):
    base = tmp_path / "base.py"
    base.write_text(
        "class C0(QCAlgorithm):\n"
        "    def initialize(self):\n"
        "        self.events = []\n"
        "    def on_margin_call(self, requests):\n"
        "        self.events.append(requests)\n"
        "        return requests\n"
        "    def on_order_event(self, event):\n"
        "        self.events.append(event)\n"
        "        return 7\n"
    )
    out = tmp_path / "bundle"
    manifest = build(base, Path(__file__).with_name("c0_plan.json"), out)
    for name, digest in manifest["files"].items():
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == digest
    monkeypatch.syspath_prepend(str(out))
    monkeypatch.delitem(sys.modules, "margin_probe_v093", raising=False)
    ns = {"QCAlgorithm": object}
    exec((out / "main.py").read_text(), ns)
    a = ns["C0"]()
    a.initialize()
    monkeypatch.setitem(sys.modules, "QuantConnect.Securities.Positions",
                        N(ReservedBuyingPowerForPositionGroupParameters=lambda portfolio, group: (portfolio, group)))
    group = N(buying_power_model=N(get_reserved_buying_power_for_position_group=lambda _: N(absolute_used_buying_power=20)))
    a.portfolio = N(cash=90, total_portfolio_value=100, total_margin_used=20, margin_remaining=80, positions=N(groups=[group]))
    a.transactions = N(get_order_by_id=lambda _: N(tag="Margin Call"))
    stats = {}
    a.set_runtime_statistic = stats.__setitem__
    a.time = datetime(2022, 11, 15, 13, 39)
    return a, stats


def test_generated_hooks_and_complete_readable_evidence(strategy):
    a, stats = strategy
    a.on_data(None)
    a.time += timedelta(minutes=1)
    a.on_data(None)
    a.time += timedelta(minutes=1)
    request, fill = native_objects()
    requests = [request]
    assert a.on_margin_call(requests) is requests
    submitted = N(fill_quantity=0)
    assert a.on_order_event(submitted) == 7
    assert not any(key.startswith("MF ") for key in stats)
    assert a.on_order_event(fill) == 7
    assert a.events == [requests, submitted, fill]

    # Use Decimal just as the real native archive reader does.
    _, fills = liquidations([{"tag":"Margin Call", "time":UTC_FILL.isoformat(), "id":1014, "events":[
        {"time":UTC_FILL.timestamp(), "symbolValue":SYMBOL, "fillQuantity":1, "fillPrice":40.05}]}])
    results = [checkpoint(stats, row, [UTC_FILL], fills, NY) for row in PLAN]
    assert [r["status"] for r in results] == ["observed"] * 4
    assert results[2]["fields"]["Request quantity"] == "1"
    assert results[3]["fields"]["Order ID"] == "1014"
    assert results[3]["fields"]["Fill symbol"] == SYMBOL
    assert results[0]["equity_less_used_and_remaining"] == "0.00"
    assert len(stats) == 14 and max(map(len, stats.values())) <= 200


@pytest.mark.parametrize("count", [0, 2])
def test_count_and_multiple_requests_keep_native_argument(strategy, count):
    a, stats = strategy
    a.time = datetime(2022, 11, 15, 13, 41)
    requests = [native_objects()[0] for _ in range(count)]
    assert a.on_margin_call(requests) is requests
    fields = checkpoint(stats, PLAN[2], [], [], NY)["fields"]
    assert fields["Request count"] == str(count)
    assert "Request symbol" not in fields


def test_one_shot_iterator_is_never_consumed(strategy):
    a, stats = strategy
    a.time = datetime(2022, 11, 15, 13, 41)
    request, _ = native_objects()
    requests = iter([request])
    assert a.on_margin_call(requests) is requests and next(requests) is request
    with pytest.raises(ValueError, match="Capture failed"):
        checkpoint(stats, PLAN[2], [], [], NY)


def test_partial_publication_keeps_original_time_and_cash(strategy):
    a, stats = strategy
    def interrupt(key, value):
        if key == "M0 Groups":
            raise RuntimeError("interrupted")
        stats[key] = value

    a.set_runtime_statistic = interrupt
    a.on_data(None)
    with pytest.raises(ValueError, match="Incomplete publication"):
        checkpoint(stats, PLAN[0], [], [], NY)
    a.set_runtime_statistic = stats.__setitem__
    a.time += timedelta(minutes=1)
    a.portfolio.cash = 75
    a.on_data(None)
    first = checkpoint(stats, PLAN[0], [], [], NY)["fields"]
    assert first["Cash"] == "90.00" and first["Time"] == "2022-11-15 13:39:00"
    assert checkpoint(stats, PLAN[1], [], [], NY)["fields"]["Cash"] == "75.00"


def test_absent_conditional_needs_complete_native_evidence(strategy):
    _, stats = strategy
    with pytest.raises(ValueError, match="Required market-data"):
        checkpoint(stats, PLAN[0], [], [], NY)
    assert checkpoint(stats, PLAN[2], [], [], NY)["status"] == "unobserved"
    with pytest.raises(ValueError, match="Expected receipt"):
        checkpoint(stats, PLAN[2], [UTC_FILL], [], NY)
    with pytest.raises(ValueError, match="Expected receipt"):
        checkpoint(stats, PLAN[3], [], [(1014, SYMBOL, 1, 40.05, UTC_FILL)], NY)


def test_regular_fill_and_mismatched_margin_fill(strategy):
    a, stats = strategy
    a.time = datetime(2022, 11, 15, 13, 41)
    _, fill = native_objects()
    a.transactions = N(get_order_by_id=lambda _: N(tag="opening trade"))
    a.on_order_event(fill)
    assert not stats
    a.transactions = N(get_order_by_id=lambda _: N(tag="Margin Call"))
    a.on_order_event(fill)
    with pytest.raises(ValueError, match="disagrees"):
        checkpoint(stats, PLAN[3], [], [], NY)


@pytest.mark.parametrize("mutation", ["missing", "extra", "amount", "time", "phase"])
def test_incomplete_and_malformed_exports_rejected(strategy, mutation):
    a, stats = strategy
    a.on_data(None)
    if mutation == "missing":
        del stats["M0 Groups"]
    elif mutation == "extra":
        stats["M0 Cash"] = "90.00"
    elif mutation == "amount":
        stats["M0 Account"] = stats["M0 Account"].replace("90.00", "NaN")
    else:
        stats["M0 Observation"] = stats["M0 Observation"].replace(
            "13:39" if mutation == "time" else "Market data",
            "14:39" if mutation == "time" else "Margin fill")
    with pytest.raises(ValueError):
        checkpoint(stats, PLAN[0], [], [], NY)


def test_archive_verifies_page_hash_identity_total_and_event(tmp_path):
    b = {"projectId":7, "backtestId":"run", "completed":True, "statistics":{"Total Orders":"1"}}
    p = tmp_path / "raw_order_pages" / "00000000.json"
    p.parent.mkdir()
    event = {"orderId":1, "orderEventId":1, "algorithmId":"run", "id":"run-1-1", "symbolValue":SYMBOL, "fillQuantity":1}
    page = {"success":True, "orders":[{"id":1, "status":3, "tag":"Margin Call", "symbol":{"value":SYMBOL}, "events":[event]}]}
    m = {"identity":{"projectId":7, "backtestId":"run"}, "orders":1, "page_size":99, "files":{}}
    def save():
        p.write_text(json.dumps(page))
        m["files"][p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
        (tmp_path / "raw_order_pages_manifest.json").write_text(json.dumps(m))
    save()
    assert read_orders(tmp_path, b) == page["orders"]
    p.write_text("{}")
    with pytest.raises(ValueError, match="checksum"):
        read_orders(tmp_path, b)
    event["algorithmId"] = "other"
    save()
    with pytest.raises(ValueError, match="event identity"):
        read_orders(tmp_path, b)
    event["algorithmId"] = "run"
    event["fillQuantity"] = 0
    save()
    with pytest.raises(ValueError, match="missing its fill"):
        read_orders(tmp_path, b)
    b["statistics"]["Total Orders"] = "0"
    with pytest.raises(ValueError, match="count"):
        read_orders(tmp_path, b)
