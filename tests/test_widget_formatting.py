# -*- coding: utf-8 -*-
"""按市场格式化行情显示的测试。"""

import unittest
from types import SimpleNamespace

from stockwidget.ui.widget import FloatLabel


def _quote(volume: int = 123456) -> dict:
    return {
        "name": "Test",
        "opening_price": 11.0,
        "prev_close": 11.111,
        "current_price": 12.3456,
        "high_price": 12.5,
        "low_price": 10.5,
        "deals_vol": volume,
        "deals_amt": 0,
        "purchaser_vol": [0, 0, 0, 0, 0],
        "purchaser_price": [0, 0, 0, 0, 0],
        "seller_vol": [0, 0, 0, 0, 0],
        "seller_price": [0, 0, 0, 0, 0],
    }


class WidgetFormattingTests(unittest.TestCase):
    def setUp(self):
        self.widget = SimpleNamespace(
            type_visible=False,
            code_visible=False,
            name_length=-1,
            costs={},
        )

    def test_all_us_securities_use_three_decimal_prices_and_share_volume(self):
        row, _ = FloatLabel._format_data(
            self.widget, "usaapl", _quote(), "美", "aapl", market="us"
        )
        self.assertEqual(row["现价"], "12.346 ")
        self.assertEqual(row["涨跌"], "+1.235")
        self.assertEqual(row["成交量"], "12.35万")

    def test_domestic_equities_display_lots(self):
        row, _ = FloatLabel._format_data(
            self.widget, "sh600000", _quote(123400), "沪", "600000", market="sh"
        )
        self.assertEqual(row["成交量"], "1234")

    def test_futures_volume_is_not_divided_by_one_hundred(self):
        row, _ = FloatLabel._format_data(
            self.widget, "au0", _quote(604495), "期", "au0", market=""
        )
        self.assertEqual(row["成交量"], "60.45万")


def _crypto_quote(last=77415.2, pct=-1.84, high=78200.0, low=76000.0,
                  vol=1000000, amt=None) -> dict:
    """模拟 Gate.io 解析结果（prev_close 由涨跌幅反推，五档恒为 0）。"""
    prev_close = last / (1 + pct / 100)
    if amt is None:
        amt = vol * last   # 均价 == 现价,便于断言
    return {
        "name": "比特币 BTC",
        "opening_price": prev_close,
        "prev_close": prev_close,
        "current_price": last,
        "high_price": high,
        "low_price": low,
        "deals_vol": vol,
        "deals_amt": amt,
        "purchaser_vol": [0, 0, 0, 0, 0],
        "purchaser_price": [0, 0, 0, 0, 0],
        "seller_vol": [0, 0, 0, 0, 0],
        "seller_price": [0, 0, 0, 0, 0],
        "date": "",
        "time": "",
    }


class CryptoFormattingTests(unittest.TestCase):
    """加密行与股票行共用 _format_data:精度自适应,盘口缺失自动显示 "-"。"""

    def setUp(self):
        self.widget = SimpleNamespace(
            type_visible=False,
            code_visible=False,
            name_length=-1,
            costs={},
        )

    def test_btc_scale_price_uses_two_decimals(self):
        row, sign = FloatLabel._format_data(
            self.widget, "cryptobtc", _crypto_quote(), "币", "btc", market="crypto"
        )
        self.assertEqual(row["现价"], "77415.20 ")
        self.assertEqual(row["涨跌"], "-1451.14")
        self.assertEqual(row["涨幅"], "-1.84%")
        self.assertEqual(sign["现价"], -1)
        self.assertEqual(sign["涨跌"], -1)

    def test_low_price_uses_adaptive_precision(self):
        row, _ = FloatLabel._format_data(
            self.widget, "cryptoshib", _crypto_quote(last=0.00001234, pct=5.0),
            "币", "shib", market="crypto",
        )
        self.assertEqual(row["现价"], "0.00001234 ")
        mid = FloatLabel._format_data(
            self.widget, "cryptoeth", _crypto_quote(last=15.5, pct=0.0),
            "币", "eth", market="crypto",
        )[0]
        self.assertEqual(mid["现价"], "15.500 ")

    def test_missing_order_book_shows_dashes(self):
        row, sign = FloatLabel._format_data(
            self.widget, "cryptobtc", _crypto_quote(), "币", "btc", market="crypto"
        )
        self.assertEqual(row["买一"], "-")
        self.assertEqual(row["卖一"], "-")
        self.assertEqual(row["委比"], "-")
        self.assertEqual(sign["买一"], 0)
        self.assertEqual(sign["卖一"], 0)

    def test_volume_amount_and_average_use_crypto_units(self):
        row, _ = FloatLabel._format_data(
            self.widget, "cryptobtc", _crypto_quote(vol=12345678),
            "币", "btc", market="crypto",
        )
        # lot_size=1(不除手),成交量 万 缩写;均价 = quote_volume/base_volume ≈ 现价
        self.assertEqual(row["成交量"], "1234.57万")
        self.assertEqual(row["成交额"], "9557.43亿")
        self.assertEqual(row["均价"], "77415.20")

    def test_kline_payload_is_valid_five_tuple(self):
        quote = _crypto_quote()
        row, _ = FloatLabel._format_data(
            self.widget, "cryptobtc", quote, "币", "btc", market="crypto"
        )
        self.assertEqual(
            row["K线"]["k"],
            (quote["prev_close"], quote["current_price"],
             quote["high_price"], quote["low_price"], quote["prev_close"]),
        )


if __name__ == "__main__":
    unittest.main()
