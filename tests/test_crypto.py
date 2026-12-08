# -*- coding: utf-8 -*-
"""加密货币行情（Gate.io）请求、解析与缓存测试。"""

import unittest
from unittest.mock import Mock, patch

import requests

from stockwidget.data import crypto
from stockwidget.core.formatters import crypto_precision


def _raw(pair="BTC_USDT", last="77415.2", pct="-1.84", high="78200.0",
         low="76000.0", base="7687.4", quote="595000000.5"):
    """构造 Gate ticker 样例（字段与官方一致，均为字符串）。"""
    return {
        "currency_pair": pair,
        "last": last,
        "change_percentage": pct,
        "high_24h": high,
        "low_24h": low,
        "base_volume": base,
        "quote_volume": quote,
    }


def _response(*items):
    response = Mock()
    response.json.return_value = list(items)
    return response


def _instruments(*keys):
    return {k: crypto.CRYPTO_CODES[k] for k in keys}


class CryptoCodesTests(unittest.TestCase):
    def test_metadata_shape(self):
        self.assertEqual(len(crypto.CRYPTO_CODES), 20)
        btc = crypto.CRYPTO_CODES["cryptobtc"]
        self.assertEqual(btc["code"], "btc")
        self.assertEqual(btc["market"], "crypto")
        self.assertEqual(btc["type"], "币")
        self.assertEqual(btc["name"], "比特币 BTC")
        self.assertEqual(btc["name_en"], "Bitcoin")
        self.assertEqual(btc["py"], "bitebi")
        self.assertEqual(btc["abbr"], "btc")

    def test_all_keys_lowercase_crypto_prefix(self):
        for key, info in crypto.CRYPTO_CODES.items():
            self.assertTrue(key.startswith("crypto"), key)
            self.assertEqual(key, key.lower())
            self.assertEqual(info["key"], key)


class ParseGateTickerTests(unittest.TestCase):
    def test_maps_to_unified_schema(self):
        entry = crypto._parse_gate_ticker(_raw(), crypto.CRYPTO_CODES["cryptobtc"])
        self.assertEqual(entry["name"], "比特币 BTC")
        self.assertEqual(entry["current_price"], 77415.2)
        self.assertAlmostEqual(entry["prev_close"], 77415.2 / (1 - 0.0184))
        self.assertEqual(entry["opening_price"], entry["prev_close"])
        self.assertEqual(entry["high_price"], 78200.0)
        self.assertEqual(entry["low_price"], 76000.0)
        self.assertEqual(entry["deals_vol"], 7687)
        self.assertEqual(entry["deals_amt"], 595000000.5)
        self.assertEqual(entry["purchaser_vol"], [0, 0, 0, 0, 0])
        self.assertEqual(entry["purchaser_price"], [0, 0, 0, 0, 0])
        self.assertEqual(entry["seller_vol"], [0, 0, 0, 0, 0])
        self.assertEqual(entry["seller_price"], [0, 0, 0, 0, 0])
        self.assertEqual(entry["date"], "")
        self.assertEqual(entry["time"], "")

    def test_prev_close_derived_from_change_percentage(self):
        positive = crypto._parse_gate_ticker(
            _raw(last="110.0", pct="10.0"), crypto.CRYPTO_CODES["cryptoeth"]
        )
        self.assertAlmostEqual(positive["prev_close"], 100.0)
        negative = crypto._parse_gate_ticker(
            _raw(last="90.0", pct="-10.0"), crypto.CRYPTO_CODES["cryptoeth"]
        )
        self.assertAlmostEqual(negative["prev_close"], 100.0)

    def test_prev_close_guard_for_minus_100_percent(self):
        # 分母趋零时昨收回退为现价，涨跌归零而非畸形
        entry = crypto._parse_gate_ticker(
            _raw(last="50.0", pct="-100"), crypto.CRYPTO_CODES["cryptobtc"]
        )
        self.assertEqual(entry["prev_close"], 50.0)
        self.assertEqual(entry["current_price"], 50.0)

    def test_invalid_payload_returns_none(self):
        info = crypto.CRYPTO_CODES["cryptobtc"]
        self.assertIsNone(crypto._parse_gate_ticker({}, info))
        self.assertIsNone(crypto._parse_gate_ticker({"last": ""}, info))
        self.assertIsNone(crypto._parse_gate_ticker({"last": "abc"}, info))
        self.assertIsNone(crypto._parse_gate_ticker(_raw(last=None), info))


class RequestGateioTests(unittest.TestCase):
    def setUp(self):
        crypto._invalidate_cache()

    def tearDown(self):
        crypto._invalidate_cache()

    def test_single_batch_request_and_whitelist_filter(self):
        response = _response(_raw(), _raw(pair="ETH_USDT", last="3500.5"))
        instruments = {
            **_instruments("cryptobtc", "cryptoeth"),
            # 白名单外的加密条目与股票条目都应被跳过
            "cryptoXXX": {"market": "crypto", "code": "xxx"},
            "sh600000": {"market": "sh", "code": "600000"},
        }
        with patch.object(crypto._GATE_SESSION, "get", return_value=response) as request:
            data = crypto.request_gateio(instruments)

        self.assertEqual(set(data), {"cryptobtc", "cryptoeth"})
        self.assertEqual(request.call_count, 1)
        self.assertEqual(request.call_args.args[0], crypto.GATE_TICKERS_URL)
        self.assertIn("User-Agent", crypto._GATE_SESSION.headers)

    def test_unknown_whitelisted_pair_missing_is_skipped(self):
        response = _response(_raw(pair="BTC_USDT"))
        with patch.object(crypto._GATE_SESSION, "get", return_value=response):
            data = crypto.request_gateio(_instruments("cryptoeth"))
        self.assertEqual(data, {})

    def test_empty_and_non_crypto_inputs(self):
        self.assertEqual(crypto.request_gateio({}), {})
        self.assertEqual(
            crypto.request_gateio({"sh600000": {"market": "sh", "code": "600000"}}),
            {},
        )


class CacheTests(unittest.TestCase):
    def setUp(self):
        crypto._invalidate_cache()

    def tearDown(self):
        crypto._invalidate_cache()

    def test_ttl_hit_skips_network(self):
        response = _response(_raw())
        with patch.object(crypto._GATE_SESSION, "get", return_value=response) as request:
            crypto.request_gateio(_instruments("cryptobtc"))
            crypto.request_gateio(_instruments("cryptobtc"))
        self.assertEqual(request.call_count, 1)

    def test_expired_ttl_refetches(self):
        response = _response(_raw())
        with patch.object(crypto._GATE_SESSION, "get", return_value=response) as request:
            crypto.request_gateio(_instruments("cryptobtc"))
            crypto._gate_cache["ts"] = 0.0  # 手动过期
            crypto.request_gateio(_instruments("cryptobtc"))
        self.assertEqual(request.call_count, 2)

    def test_failure_clears_cache_and_raises(self):
        with patch.object(
            crypto._GATE_SESSION, "get",
            side_effect=requests.exceptions.ConnectionError("boom"),
        ):
            with self.assertRaises(requests.RequestException):
                crypto.request_gateio(_instruments("cryptobtc"))
        self.assertEqual(crypto._gate_cache["ts"], 0.0)
        self.assertEqual(crypto._gate_cache["pairs"], {})


class CryptoPrecisionTests(unittest.TestCase):
    def test_precision_scales_with_magnitude(self):
        self.assertEqual(crypto_precision(0.00001234), 8)   # SHIB 量级
        self.assertEqual(crypto_precision(0.15), 6)
        self.assertEqual(crypto_precision(15.5), 3)
        self.assertEqual(crypto_precision(77415.2), 2)      # BTC 量级


if __name__ == "__main__":
    unittest.main()
