"""Review 0.9.3 human-readable statistics against the full C0 native order tape."""
import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from strategies.sstrangle.poc.v092.probe import validate_plan
from .margin_probe import COMMON, FILL, MONEY, PHASES
from .native import read_orders


# One side may carry whole seconds while the other keeps fractions. LEAN's native
# event time is also a float, so even equal instants can differ by a microsecond.
FILL_TIME_TOLERANCE = timedelta(seconds=1)


def number(value):
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("Invalid numeric statistic") from exc
    if not parsed.is_finite():
        raise ValueError("Nonfinite statistic")
    return parsed


def integer(value):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise ValueError("Invalid integer statistic")
    return int(value)


def utc_time(stamp):
    result = datetime.fromisoformat(stamp)
    if result.tzinfo is None:
        raise ValueError("Native time needs a UTC offset")
    return result.astimezone(timezone.utc)


def liquidations(orders):
    tagged = []
    fills = []
    for order in orders:
        if (order.get("tag") or "").strip().casefold() != "margin call":
            continue
        tagged.append(utc_time(order["time"]))
        for event in order["events"]:
            qty = number(event["fillQuantity"])
            if qty:
                fills.append((order["id"], event["symbolValue"], qty, number(event["fillPrice"]),
                              datetime.fromtimestamp(event["time"], timezone.utc)))
    return tagged, fills


def native_fill_exists(claimed, fills):
    """Match order, symbol, quantity and price exactly, and time within one second."""
    return any(claimed[:-1] == fill[:-1] and abs(claimed[-1] - fill[-1]) < FILL_TIME_TOLERANCE
               for fill in fills)


AMOUNT = r"(-?[0-9]+\.[0-9]{2})"
QUANTITY = r"([+-]?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)"
ACCOUNT_LINE = re.compile(rf"Cash {AMOUNT}, equity {AMOUNT}, margin used {AMOUNT}, margin remaining {AMOUNT}")
GROUP_LINE = re.compile(rf"([0-9]+) groups, total reserve {AMOUNT}, largest reserve {AMOUNT}")
REQUEST_LINE = re.compile(rf"1 request, quantity {QUANTITY}, symbol (.+)")
FILL_LINE = re.compile(rf"Order ([0-9]+), quantity {QUANTITY}, price {QUANTITY}, UTC ([^,]+), symbol (.+)")


def parse_line(pattern, value, labels):
    match = pattern.fullmatch(value)
    if match is None:
        raise ValueError(f"Invalid readable statistic for {labels[0]}")
    return dict(zip(labels, match.groups(), strict=True))


def unpack_summary(lines, phase):
    marker = lines.get("Observation", "")
    phase_label = PHASES[phase]
    if not isinstance(marker, str) or not marker.startswith(phase_label + " at "):
        raise ValueError(f"Incomplete publication ({marker})")
    expected = {"Account", "Groups", "Observation"}
    if phase == "on_margin_call":
        expected.add("Requests")
    if phase == "on_order_event":
        expected.add("Fill")
    if set(lines) != expected or not all(isinstance(v, str) and len(v) <= 200 for v in lines.values()):
        raise ValueError("Incorrect readable statistic fields")
    fields = {"State": "Complete", "Phase": phase_label, "Time": marker.removeprefix(phase_label + " at ")}
    fields.update(parse_line(ACCOUNT_LINE, lines["Account"], ("Cash", "Equity", "Margin used", "Margin remaining")))
    fields.update(parse_line(GROUP_LINE, lines["Groups"], ("Group count", "Group reserves", "Largest reserve")))
    if "Requests" in lines:
        line = lines["Requests"]
        multiple = re.fullmatch(r"([0-9]+) requests", line)
        if multiple:
            fields["Request count"] = multiple[1]
        else:
            fields["Request count"] = "1"
            fields.update(parse_line(REQUEST_LINE, line, ("Request quantity", "Request symbol")))
    if "Fill" in lines:
        fields.update(parse_line(FILL_LINE, lines["Fill"], ("Order ID", "Fill quantity", "Fill price", "Fill UTC", "Fill symbol")))
    return fields


def checkpoint(stats, row, tagged, fills, zone):
    phase = row["phase"]
    start, end = (datetime.fromisoformat(row[key]) for key in ("start", "end"))
    prefix = row["prefix"] + " "
    fields = {key[len(prefix):]: value for key, value in stats.items() if key.startswith(prefix)}
    if not fields:
        if phase == "on_data":
            raise ValueError("Required market-data receipt is missing")
        times = tagged if phase == "on_margin_call" else [fill[-1] for fill in fills]
        if any(start <= t.astimezone(zone).replace(tzinfo=None) <= end for t in times):
            raise ValueError("Expected receipt for native margin intervention is missing")
        return {"status": "unobserved", "native_events_in_window": 0}

    # The first 0.9.3 cloud candidate published one key per field.
    if fields.keys() & {"Observation", "Account", "Groups", "Requests", "Fill"}:
        fields = unpack_summary(fields, phase)

    if fields.get("State") != "Complete":
        raise ValueError(f"Incomplete publication ({fields.get('State')}, {fields.get('Error', 'no error detail')})")
    required = set(COMMON)
    if phase == "on_margin_call":
        required.add("Request count")
        if integer(fields.get("Request count")) == 1:
            required.update(("Request symbol", "Request quantity"))
    elif phase == "on_order_event":
        required.update(FILL)
    if set(fields) != required or not all(isinstance(v, str) and v.strip() for v in fields.values()):
        raise ValueError("Incorrect receipt fields")
    observed = datetime.fromisoformat(fields["Time"])
    if fields["Phase"] != PHASES[phase] or observed.tzinfo is not None or not start <= observed <= end:
        raise ValueError("Receipt phase or algorithm time mismatch")
    values = {key: number(fields[key]) for key in MONEY}
    groups = integer(fields["Group count"])
    if "Request quantity" in fields and number(fields["Request quantity"]) == 0:
        raise ValueError("Zero liquidation request quantity")
    if phase == "on_order_event":
        claimed = (integer(fields["Order ID"]), fields["Fill symbol"], number(fields["Fill quantity"]),
                   number(fields["Fill price"]), utc_time(fields["Fill UTC"]))
        if not native_fill_exists(claimed, fills):
            raise ValueError("Fill receipt disagrees with native margin-call events")

    return {
        "status": "observed", "fields": fields, "groups": groups,
        "equity_less_used_and_remaining": str(values["Equity"] - values["Margin used"] - values["Margin remaining"]),
        "group_reserves_less_margin_used": str(values["Group reserves"] - values["Margin used"]),
    }


def review(folder, plan):
    response = json.loads((folder / "backtest.json").read_text())
    if response.get("success") is not True:
        raise ValueError("Missing successful backtest read")
    backtest = response["backtest"]
    orders = read_orders(folder, backtest)
    tagged, fills = liquidations(orders)
    rows = {}
    zone = ZoneInfo("America/New_York")
    for row in validate_plan(plan):
        try:
            rows[row["prefix"]] = checkpoint(backtest["runtimeStatistics"], row, tagged, fills, zone)
        except (ValueError, TypeError, KeyError) as exc:
            raise ValueError(f"Invalid {row['prefix']} checkpoint: {exc}") from exc
    return {
        "project_id": backtest["projectId"], "backtest_id": backtest["backtestId"],
        "native_status": backtest["status"], "orders": len(orders),
        "margin_orders": len(tagged), "margin_fill_events": len(fills), "checkpoints": rows,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--run", type=Path, required=True)
    cli.add_argument("--plan", type=Path, required=True)
    args = cli.parse_args()
    print(json.dumps(review(args.run, json.loads(args.plan.read_text())), indent=2))
