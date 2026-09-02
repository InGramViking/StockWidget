# -*- coding: utf-8 -*-
"""代码搜索和建议逻辑测试。"""

import unittest

from stockwidget.core.code_search import find_suggestions, normalize_stock_entry


CODES = {
    "sh600519": {
        "code": "600519",
        "market": "sh",
        "name": "贵州茅台",
        "type": "沪",
        "py": "guizhoumaotai",
        "abbr": "gzmt",
    },
    "sh600036": {
        "code": "600036",
        "market": "sh",
        "name": "招商银行",
        "type": "沪",
        "py": "zhaoshangyinhang",
        "abbr": "zsyh",
    },
    "usaapl": {
        "code": "aapl",
        "market": "us",
        "name": "苹果",
        "type": "美",
        "name_en": "Apple Inc.",
        "abbr": "",
    },
    "usmsft": {
        "code": "msft",
        "market": "us",
        "name": "微软",
        "type": "美",
        "engname": "Microsoft Corporation",
        "abbr": "wr",
    },
    "gbnky": {
        "code": "nky",
        "market": "gb",
        "name": "日经225指数",
        "type": "指",
        "py": "rijing225zhishu",
        "abbr": "rj225zs",
        "name_en": "",
    },
}


class NormalizeEntryTests(unittest.TestCase):
    def test_key_built_from_market_and_code(self):
        entry = normalize_stock_entry(
            {"market": "sh", "code": "600519", "name": "茅台"}
        )
        self.assertEqual(entry["key"], "sh600519")
        self.assertEqual(entry["code"], "600519")

    def test_code_zfill_for_a_share(self):
        entry = normalize_stock_entry({"market": "sz", "code": "1"})
        self.assertEqual(entry["code"], "000001")

    def test_name_en_accepts_legacy_engname(self):
        entry = normalize_stock_entry({"engname": "Microsoft Corporation"})
        self.assertEqual(entry["name_en"], "microsoft corporation")


class FindSuggestionsTests(unittest.TestCase):
    def test_by_code(self):
        self.assertEqual(find_suggestions(CODES, "600519")[0]["key"], "sh600519")

    def test_by_pinyin_abbr(self):
        self.assertEqual(find_suggestions(CODES, "gzmt")[0]["name"], "贵州茅台")

    def test_by_pinyin_full(self):
        self.assertEqual(find_suggestions(CODES, "zhaoshang")[0]["name"], "招商银行")

    def test_by_english_name(self):
        self.assertEqual(find_suggestions(CODES, "apple")[0]["key"], "usaapl")

    def test_by_legacy_english_name(self):
        self.assertEqual(find_suggestions(CODES, "microsoft")[0]["key"], "usmsft")

    def test_by_global_index_prefix(self):
        self.assertEqual(find_suggestions(CODES, "gbnky")[0]["key"], "gbnky")
        self.assertEqual(find_suggestions(CODES, "nky")[0]["key"], "gbnky")

    def test_empty_query(self):
        self.assertEqual(find_suggestions(CODES, ""), [])

    def test_no_match(self):
        self.assertEqual(find_suggestions(CODES, "zzzzzznothing"), [])


class CryptoSearchTests(unittest.TestCase):
    """内置加密货币表与市场代码表合并后参与搜索（设置面板即如此调用）。"""

    def _merged(self):
        from stockwidget.data.crypto import CRYPTO_CODES
        return {**CODES, **CRYPTO_CODES}

    def test_search_by_ticker(self):
        self.assertEqual(find_suggestions(self._merged(), "btc")[0]["key"], "cryptobtc")

    def test_search_by_chinese_name(self):
        # "比特币" 同时命中 BTC/比特币现金(BCH)，取无歧义的以太坊验证中文名搜索
        self.assertEqual(find_suggestions(self._merged(), "以太坊")[0]["key"], "cryptoeth")
        keys = [item["key"] for item in find_suggestions(self._merged(), "比特币", limit=10)]
        self.assertIn("cryptobtc", keys)
        self.assertIn("cryptobch", keys)

    def test_search_by_english_name(self):
        self.assertEqual(find_suggestions(self._merged(), "bitcoin")[0]["key"], "cryptobtc")

    def test_search_by_pinyin(self):
        self.assertEqual(find_suggestions(self._merged(), "bitebi")[0]["key"], "cryptobtc")

    def test_crypto_metadata_normalizes(self):
        entry = normalize_stock_entry({"key": "cryptobtc", **self._merged()["cryptobtc"]})
        self.assertEqual(entry["market"], "crypto")
        self.assertEqual(entry["code"], "btc")
        self.assertEqual(entry["type"], "币")
        self.assertEqual(entry["name"], "比特币 BTC")

    def test_stock_search_unaffected_by_crypto_codes(self):
        self.assertEqual(find_suggestions(self._merged(), "600519")[0]["key"], "sh600519")


if __name__ == "__main__":
    unittest.main()
