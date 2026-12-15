"""One-day account that forces a native margin call. It tests callbacks, not a strategy.

It sells one SPXW put at 13:30, then withdraws cash at 13:40 until equity is half the
used margin. LEAN's next margin scan should request and fill the buyback by itself.
"""
from AlgorithmImports import *


class MarginCallbackFixture(QCAlgorithm):
    def initialize(self):
        self.set_start_date(2022, 11, 15)
        self.set_end_date(2022, 11, 15)
        self.set_time_zone(TimeZones.NEW_YORK)
        self.set_cash(200000)
        self.set_brokerage_model(BrokerageName.INTERACTIVE_BROKERS_BROKERAGE, AccountType.MARGIN)
        self.index = self.add_index("SPX", Resolution.MINUTE).symbol
        option = self.add_index_option(self.index, "SPXW", Resolution.MINUTE)
        option.set_filter(lambda u: u.include_weeklys().strikes(-20, 0).expiration(0, 0))
        self.option = option.symbol
        self.sold = None
        self.withdrawn = 0.0
        self.margin_fills = 0

    def on_data(self, data):
        clock = (self.time.hour, self.time.minute)
        if self.sold is None and (13, 30) <= clock < (13, 39):
            self.sell_put(data)
        elif self.sold is not None and not self.withdrawn and clock == (13, 40):
            self.withdraw()

    def sell_put(self, data):
        chain = data.option_chains.get(self.option)
        spot = float(self.securities[self.index].price)
        puts = [c for c in chain or [] if c.right == OptionRight.PUT and c.expiry.date() == self.time.date()
                and float(c.strike) < spot and 0 < float(c.bid_price) <= float(c.ask_price)]
        if puts:
            self.sold = max(puts, key=lambda c: float(c.strike)).symbol
            self.market_order(self.sold, -1, tag="callback fixture opening")

    def withdraw(self):
        if not self.portfolio[self.sold].invested:
            return
        equity = float(self.portfolio.total_portfolio_value)
        self.withdrawn = equity - float(self.portfolio.total_margin_used) / 2
        self.portfolio.cash_book["USD"].add_amount(-self.withdrawn)

    def on_order_event(self, event):
        order = self.transactions.get_order_by_id(event.order_id)
        if event.fill_quantity and str(order.tag).strip().casefold() == "margin call":
            self.margin_fills += 1

    def on_end_of_algorithm(self):
        self.set_runtime_statistic("Fixture withdrawal", f"{self.withdrawn:.2f}")
        self.set_runtime_statistic("Fixture margin fills", str(self.margin_fills))
