"""Read a complete native order export for one terminal QuantConnect backtest."""
import hashlib
import json

from strategies.sstrangle.poc.v090.cloud_evidence import published_order_count


def read_orders(folder, backtest):
    count = published_order_count(backtest)
    manifest = json.loads((folder / "raw_order_pages_manifest.json").read_text())
    identity = {key: backtest[key] for key in ("projectId", "backtestId")}
    if count is None or manifest["identity"] != identity or manifest["orders"] != count:
        raise ValueError("Order archive identity or published count mismatch")
    size = manifest["page_size"]
    if type(size) is not int or size <= 0:
        raise ValueError("Invalid order page size")
    pages = [f"{start:08d}.json" for start in range(0, count, size)]
    if set(pages) != set(manifest["files"]):
        raise ValueError("Missing or unexpected order page")
    orders = []
    seen_orders = set()
    seen_events = set()
    for name in pages:
        raw = (folder / "raw_order_pages" / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest["files"][name]:
            raise ValueError(f"Order page checksum mismatch for {name}")
        page = json.loads(raw)
        rows = page["orders"]
        if isinstance(rows, dict):
            rows = list(rows.values())
        if page.get("success") is not True or not isinstance(rows, list) or len(rows) != min(size, count - len(orders)):
            raise ValueError(f"Incomplete order page {name}")
        for order in rows:
            if not isinstance(order.get("tag"), str) or not isinstance(order.get("symbol", {}).get("value"), str):
                raise ValueError("Order lacks its native tag or symbol")
            order_id = order["id"]
            if type(order_id) is not int or order_id in seen_orders:
                raise ValueError("Invalid or duplicate native order")
            seen_orders.add(order_id)
            events = order["events"]
            if not isinstance(events, list) or not events:
                raise ValueError("Missing native order events")
            for event in events:
                event_key = (order_id, event["orderEventId"])
                if (event["id"] != f"{identity['backtestId']}-{order_id}-{event['orderEventId']}"
                        or event["symbolValue"] != order["symbol"]["value"]):
                    raise ValueError("Native event identity mismatch")
                if (event["algorithmId"] != identity["backtestId"] or event["orderId"] != order_id
                        or event_key in seen_events):
                    raise ValueError("Native event identity mismatch")
                seen_events.add(event_key)
            if order.get("status") in (2, 3) and not any(event["fillQuantity"] for event in events):
                raise ValueError("Native filled order is missing its fill events")
        orders.extend(rows)
    return orders
