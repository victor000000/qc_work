"""Algorithm callbacks for public account statistics. This module also runs on LEAN."""
from datetime import datetime, timezone
from math import isfinite

PHASES = {
    "on_data": "Market data",
    "on_margin_call": "Margin call",
    "on_order_event": "Margin fill",
}
MONEY = ("Cash", "Equity", "Margin used", "Margin remaining", "Group reserves", "Largest reserve")
COMMON = ("State", "Phase", "Time", *MONEY, "Group count")
FILL = ("Order ID", "Fill symbol", "Fill quantity", "Fill price", "Fill UTC")


def money(value):
    value = float(value)
    if not isfinite(value):
        raise ValueError("Nonfinite account value")
    return f"{value:.2f}"


def account_fields(algorithm):
    from QuantConnect.Securities.Positions import ReservedBuyingPowerForPositionGroupParameters

    portfolio = algorithm.portfolio
    reserves = []
    for group in portfolio.positions.groups:
        parameters = ReservedBuyingPowerForPositionGroupParameters(portfolio, group)
        result = group.buying_power_model.get_reserved_buying_power_for_position_group(parameters)
        reserves.append(float(result.absolute_used_buying_power))
    return {
        "Cash": money(portfolio.cash),
        "Equity": money(portfolio.total_portfolio_value),
        "Margin used": money(portfolio.total_margin_used),
        "Margin remaining": money(portfolio.margin_remaining),
        "Group count": str(len(reserves)),
        "Group reserves": money(sum(reserves)),
        "Largest reserve": money(max(reserves, default=0)),
    }


def request_fields(requests):
    # symbol.value is the ticker in the native order tape. str(symbol) can return
    # LEAN's internal ID instead when the contract is absent from its symbol cache.
    # LEAN supplies an indexed collection. Iterating a one-shot argument could
    # consume liquidation requests before the native handler receives them.
    count = len(requests)
    result = {"Request count": str(count)}
    if count == 1:
        request = requests[0]
        result.update({"Request symbol": request.symbol.value, "Request quantity": str(request.quantity)})
    return result


def fill_fields(algorithm, event):
    if not event.fill_quantity:
        return None
    order = algorithm.transactions.get_order_by_id(event.order_id)
    if not order or str(order.tag).strip().casefold() != "margin call":
        return None
    stamp = event.utc_time
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return {
        "Order ID": str(event.order_id),
        "Fill symbol": event.symbol.value,
        "Fill quantity": str(event.fill_quantity),
        "Fill price": str(event.fill_price),
        "Fill UTC": stamp.astimezone(timezone.utc).isoformat(sep=" "),
    }


def readable_fields(algorithm, phase, detail):
    account = account_fields(algorithm)
    fields = {
        "Account": (
            f"Cash {account['Cash']}, equity {account['Equity']}, "
            f"margin used {account['Margin used']}, margin remaining {account['Margin remaining']}"
        ),
        "Groups": (
            f"{account['Group count']} groups, total reserve {account['Group reserves']}, "
            f"largest reserve {account['Largest reserve']}"
        ),
    }
    if phase == "on_margin_call":
        count = detail["Request count"]
        fields["Requests"] = (
            f"1 request, quantity {detail['Request quantity']}, symbol {detail['Request symbol']}"
            if count == "1" else f"{count} requests"
        )
    elif phase == "on_order_event":
        fields["Fill"] = (
            f"Order {detail['Order ID']}, quantity {detail['Fill quantity']}, price {detail['Fill price']}, "
            f"UTC {detail['Fill UTC']}, symbol {detail['Fill symbol']}"
        )
    if any(len(value) > 200 for value in fields.values()):
        raise ValueError("Observation exceeds the runtime statistic value limit")
    return fields


class MarginProbe:
    """The assembler validates the plan before embedding it in the cloud file."""

    def __init__(self, plan):
        self.windows = {}
        for row in plan:
            self.windows.setdefault(row["phase"], []).append((
                row["prefix"], datetime.fromisoformat(row["start"]), datetime.fromisoformat(row["end"])
            ))
        self.pending = {}
        self.done = set()

    def observe(self, algorithm, phase, context=None):
        for prefix, start, end in self.windows.get(phase, ()):
            if prefix in self.done:
                continue
            try:
                if prefix not in self.pending:
                    if not start <= algorithm.time <= end:
                        continue
                    detail = {}
                    if phase == "on_order_event":
                        detail = fill_fields(algorithm, context)
                        if detail is None:
                            continue
                    stamp = algorithm.time.isoformat(sep=" ")
                    try:
                        if phase == "on_margin_call":
                            detail = request_fields(context)
                        fields = readable_fields(algorithm, phase, detail)
                        state = f"{PHASES[phase]} at {stamp}"
                    except Exception as exc:
                        fields = {}
                        state = f"Capture failed with {type(exc).__name__} at {stamp}"
                    self.pending[prefix] = (fields, state)

                fields, state = self.pending[prefix]
                write = algorithm.set_runtime_statistic
                write(prefix + " Observation", "Recording")
                for field, value in fields.items():
                    write(prefix + " " + field, value)
                write(prefix + " Observation", state)
                self.done.add(prefix)
                del self.pending[prefix]
            except Exception:
                # A missing/incomplete publication is visible to the independent
                # reader. A later callback can publish the original frozen fields.
                continue
