# -*- coding: utf-8 -*-
"""行情请求代码和东财响应解析测试。"""

import unittest
from unittest.mock import Mock, patch

import requests

from stockwidget.data import quotes
from stockwidget.data.quotes import _em_secid, _sina_code


class ExplicitMarketMetadataTests(unittest.TestCase):
    def test_same_raw_code_keeps_markets_distinct(self):
        shanghai = {"market": "sh", "code": "000001"}
        shenzhen = {"market": "sz", "code": "000001"}

        self.assertEqual(_sina_code(shanghai), "sh000001")
        self.assertEqual(_sina_code(shenzhen), "sz000001")
        self.assertEqual(_em_secid(shanghai), "1.000001")
        self.assertEqual(_em_secid(shenzhen), "0.000001")

    def test_futures_uses_empty_market_and_raw_code(self):
        future = {"market": "", "code": "au0"}
        self.assertEqual(_sina_code(future), "nf_AU0")
        self.assertEqual(_em_secid(future), "113.aum")


class SinaVolumeUnitTests(unittest.TestCase):
    @staticmethod
    def _index_parts(volume: str) -> list[str]:
        parts = ["0"] * 32
        parts[0] = "指数"
        parts[1:6] = ["10", "9", "11", "12", "8"]
        parts[8] = volume
        parts[9] = "5000"
        return parts

    def test_shanghai_index_lots_are_normalized_to_shares(self):
        entry = quotes._parse_sina_a(
            self._index_parts("1234"), is_index=True, market="sh"
        )
        self.assertEqual(entry["deals_vol"], 123400)

    def test_shenzhen_index_is_already_in_shares(self):
        entry = quotes._parse_sina_a(
            self._index_parts("1234"), is_index=True, market="sz"
        )
        self.assertEqual(entry["deals_vol"], 1234)

    def test_hong_kong_index_is_already_in_shares(self):
        parts = ["0"] * 19
        parts[0:7] = ["HSI", "恒生指数", "10", "9", "12", "8", "11"]
        parts[11] = "5000"
        parts[12] = "1234"
        entry = quotes._parse_sina_hk(parts, is_index=True)
        self.assertEqual(entry["deals_vol"], 1234)

    def test_us_index_is_already_in_shares(self):
        parts = ["0"] * 31
        parts[0] = "纳斯达克"
        parts[1] = "11"
        parts[3] = "2026-08-29 05:30:00"
        parts[5:8] = ["10", "12", "8"]
        parts[10] = "1234"
        parts[26] = "9"
        entry = quotes._parse_sina_us(parts, is_index=True)
        self.assertEqual(entry["deals_vol"], 1234)

    def test_futures_volume_is_contract_count(self):
        parts = ["0"] * 18
        parts[0] = "黄金连续"
        parts[1] = "150000"
        parts[2:8] = ["10", "12", "8", "10", "11", "11"]
        parts[10] = "9"
        parts[14] = "1234"
        entry = quotes._parse_sina_futures(parts)
        self.assertEqual(entry["deals_vol"], 1234)


class CryptoRoutingTests(unittest.TestCase):
    """request_quote 对加密币（market=="crypto"）的恒走 Gate.io 分流与降级。"""

    @staticmethod
    def _crypto(code="btc"):
        return {"market": "crypto", "code": code}

    def test_crypto_routed_to_gate_under_eastmoney_source(self):
        instruments = {
            "cryptobtc": self._crypto(),
            "sh600000": {"market": "sh", "code": "600000"},
        }
        gate_data = {"cryptobtc": {"name": "比特币 BTC", "current_price": 77415.2}}
        em_data = {"sh600000": {"name": "浦发银行"}}
        with (
            patch.object(quotes, "request_gateio", return_value=gate_data) as gate,
            patch.object(quotes, "request_eastmoney", return_value=([True], em_data)) as em,
        ):
            data = quotes.request_quote(instruments, source="eastmoney")

        gate.assert_called_once_with({"cryptobtc": self._crypto()})
        em.assert_called_once_with({"sh600000": {"market": "sh", "code": "600000"}})
        self.assertEqual(data, {**gate_data, **em_data})

    def test_crypto_routed_to_gate_under_sina_source(self):
        instruments = {"cryptobtc": self._crypto()}
        with (
            patch.object(quotes, "request_gateio", return_value={}) as gate,
            patch.object(quotes, "request_sina", return_value={}) as sina,
        ):
            quotes.request_quote(instruments, source="sina")
        gate.assert_called_once()
        # 仅加密时股票源无需发起空请求
        sina.assert_not_called()

    def test_gate_failure_keeps_stocks(self):
        instruments = {
            "cryptobtc": self._crypto(),
            "sh600000": {"market": "sh", "code": "600000"},
        }
        stock_data = {"sh600000": {"name": "浦发银行", "current_price": 9.0}}
        with (
            patch.object(quotes, "request_gateio",
                         side_effect=requests.exceptions.ConnectionError("boom")),
            patch.object(quotes, "request_sina", return_value=stock_data),
        ):
            data = quotes.request_quote(instruments)
        # 股票兜底:加密行本次缺失,不抛错
        self.assertEqual(data, stock_data)

    def test_gate_failure_raises_when_only_crypto(self):
        with (
            patch.object(quotes, "request_gateio",
                         side_effect=requests.exceptions.ConnectionError("boom")),
            patch.object(quotes, "request_sina", return_value={}),
        ):
            with self.assertRaises(requests.exceptions.ConnectionError):
                quotes.request_quote({"cryptobtc": self._crypto()})

    @staticmethod
    def _response(payload):
        response = Mock()
        response.json.return_value = payload
        return response

    def test_stable_host_and_preopen_placeholders(self):
        response = self._response(
            {
                "data": {
                    "diff": [
                        {
                            "f12": "600000",
                            "f13": 1,
                            "f14": "浦发银行",
                            "f2": "-",
                            "f5": "-",
                            "f6": "-",
                            "f15": "-",
                            "f16": "-",
                            "f17": "-",
                            "f18": 9.08,
                            "f31": "-",
                            "f32": "-",
                        }
                    ]
                }
            }
        )
        instruments = {
            "sh600000": {"market": "sh", "code": "600000", "type": "沪"}
        }
        with patch.object(quotes._EM_SESSION, "get", return_value=response) as request:
            _, data = quotes.request_eastmoney(instruments)

        self.assertEqual(
            quotes._EM_QUOTE_URL,
            "https://push2delay.eastmoney.com/api/qt/ulist.np/get",
        )
        self.assertEqual(data["sh600000"]["current_price"], 0)
        self.assertEqual(data["sh600000"]["prev_close"], 9.08)
        self.assertEqual(data["sh600000"]["deals_vol"], 0)
        self.assertEqual(data["sh600000"]["purchaser_price"], [0, 0, 0, 0, 0])
        self.assertEqual(data["sh600000"]["seller_price"], [0, 0, 0, 0, 0])
        self.assertNotIn("f31", request.call_args.kwargs["params"]["fields"])
        self.assertEqual(request.call_count, 1)

    def test_eastmoney_does_not_call_sina(self):
        response = self._response(
            {
                "data": {
                    "diff": [
                        {
                            "f12": "600000",
                            "f13": 1,
                            "f14": "浦发银行",
                            "f2": 9.05,
                            "f5": 1724,
                            "f6": 1560220,
                            "f15": 9.05,
                            "f16": 9.05,
                            "f17": 9.05,
                            "f18": 9.08,
                            "f31": 9.05,
                            "f32": 9.06,
                        }
                    ]
                }
            }
        )
        instruments = {
            "sh600000": {"market": "sh", "code": "600000", "type": "沪"}
        }
        with (
            patch.object(quotes._EM_SESSION, "get", return_value=response) as request,
            patch.object(quotes, "request_sina") as request_sina,
        ):
            _, data = quotes.request_eastmoney(instruments)

        entry = data["sh600000"]
        self.assertEqual(entry["name"], "浦发银行")
        self.assertEqual(entry["current_price"], 9.05)
        self.assertEqual(entry["deals_vol"], 172400)
        self.assertEqual(entry["purchaser_price"], [0, 0, 0, 0, 0])
        self.assertEqual(entry["purchaser_vol"], [0, 0, 0, 0, 0])
        self.assertEqual(entry["seller_price"], [0, 0, 0, 0, 0])
        self.assertEqual(entry["seller_vol"], [0, 0, 0, 0, 0])
        self.assertEqual(request.call_count, 1)
        request_sina.assert_not_called()


if __name__ == "__main__":
    unittest.main()
