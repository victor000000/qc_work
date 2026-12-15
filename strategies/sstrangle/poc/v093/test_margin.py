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
from .receipt import checkpoint, liquidations, number


PLAN = json.loads(Path(__file__).with_name("c0_plan.json").read_text())
NY = ZoneInfo("America/New_York")
UTC_FILL = datetime(2022, 11, 15, 18, 41, tzinfo=timezone.utc)
SYMBOL = "SPXW  221115P03990000"


def native_objects():
    class Symbol:
        value = SYMBOL

        def __str__(self):
            return "SPXW 322MQXLBCZMWE|SPX 31"  # LEAN's form for an uncached symbol

    return N(symbol=Symbol(), quantity=1), N(
        fill_quantity=1, fill_price=40.05, order_id=1014, symbol=Symbol(), utc_time=UTC_FILL,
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


@pytest.mark.parametrize("receipt_us, native, accepted", [
    (0, {}, True),
    (0, {"time": 0.734}, True),
    (734567, {"time": 0}, True),
    (734567, {"time": 0.734567}, True),
    (0, {"time": 1}, False),
    (0, {"time": -1}, False),
    (0, {"fillPrice": 40.10}, False),
    (0, {"fillQuantity": 2}, False),
    (0, {"symbolValue": "SPXW  221115P03970000"}, False),
])
def test_fill_time_precision_does_not_hide_a_genuine_fill(strategy, receipt_us, native, accepted):
    a, stats = strategy
    a.time = datetime(2022, 11, 15, 13, 41)
    _, fill = native_objects()
    fill.utc_time = UTC_FILL.replace(microsecond=receipt_us)
    a.on_order_event(fill)
    event = {"symbolValue": SYMBOL, "fillQuantity": 1, "fillPrice": 40.05, **native}
    event["time"] = UTC_FILL.timestamp() + native.get("time", 0)
    _, fills = liquidations([{"tag": "Margin Call", "time": UTC_FILL.isoformat(), "id": 1014, "events": [event]}])
    if accepted:
        assert checkpoint(stats, PLAN[3], [], fills, NY)["status"] == "observed"
    else:
        with pytest.raises(ValueError, match="disagrees"):
            checkpoint(stats, PLAN[3], [], fills, NY)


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


def test_callback_fixture_withdraws_once_and_both_callbacks_are_verified(tmp_path, monkeypatch):
    here = Path(__file__).parent
    out = tmp_path / "bundle"
    build(here / "callback_fixture.py", here / "callback_plan.json", out)
    monkeypatch.syspath_prepend(str(out))
    monkeypatch.delitem(sys.modules, "margin_probe_v093", raising=False)
    monkeypatch.setitem(sys.modules, "AlgorithmImports", N(QCAlgorithm=object, OptionRight=N(PUT="P")))
    monkeypatch.setitem(sys.modules, "QuantConnect.Securities.Positions",
                        N(ReservedBuyingPowerForPositionGroupParameters=lambda portfolio, group: None))
    ns = {}
    exec((out / "main.py").read_text(), ns)
    a = ns["MarginCallbackFixture"]()
    # Initialization only configures LEAN, so set the state it would leave behind.
    a._v093_probe = ns["MarginProbe"](ns["_v093_plan"])
    a.index, a.option, a.sold, a.withdrawn, a.margin_fills = "SPX", "SPXW", None, 0.0, 0
    a.securities = {"SPX": N(price=3990)}
    stats, orders, tag = {}, [], N(tag="callback fixture opening")
    a.set_runtime_statistic = stats.__setitem__
    a.market_order = lambda symbol, quantity, tag: orders.append((symbol, quantity, tag))
    a.transactions = N(get_order_by_id=lambda _: tag)

    class Portfolio:
        cash = 203000.0
        total_margin_used = 60000.0
        positions = N(groups=[N(buying_power_model=N(
            get_reserved_buying_power_for_position_group=lambda _: N(absolute_used_buying_power=60000)))])
        total_portfolio_value = property(lambda self: self.cash - 3000)
        margin_remaining = property(lambda self: self.total_portfolio_value - self.total_margin_used)
        __getitem__ = lambda self, symbol: N(invested=True)

        @property
        def cash_book(self):
            return {"USD": N(add_amount=lambda amount: setattr(self, "cash", self.cash + amount))}

    a.portfolio = Portfolio()
    day = datetime(2022, 11, 15)
    chain = [N(symbol=f"P{k}", right="P", strike=k, expiry=day, bid_price=1, ask_price=2) for k in (3975, 3985, 3995)]
    for minute in (30, 31, 39, 40, 41):
        a.time = day + timedelta(hours=13, minutes=minute)
        if minute == 41:
            a.on_margin_call([native_objects()[0]])
            tag.tag = "Margin Call"
            a.on_order_event(native_objects()[1])
        a.on_data(N(option_chains={"SPXW": chain}))
    a.on_end_of_algorithm()
    assert orders == [("P3985", -1, "callback fixture opening")]
    assert a.withdrawn == 170000 and a.portfolio.total_portfolio_value == 30000
    assert stats["Fixture margin fills"] == "1"
    plan = json.loads((here / "callback_plan.json").read_text())
    results = [checkpoint(stats, row, [UTC_FILL], [(1014, SYMBOL, 1, number(40.05), UTC_FILL)], NY) for row in plan]
    assert [r["status"] for r in results] == ["observed"] * 4
    assert results[1]["fields"]["Equity"] == "200000.00"  # observed before the withdrawal
    assert results[2]["fields"]["Margin remaining"] == "-30000.00"
