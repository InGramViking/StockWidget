# -*- coding: utf-8 -*-
"""加密货币实时行情数据源(Gate.io 公共 API,免 key)。

**批量单请求 + TTL 缓存**：不带参数请求全部 spot tickers(gzip 后 ~115KB,
实测 ~0.55s),本地按 *_USDT 过滤,对 StockWidget 2 秒级刷新毫无压力,
且远低于 Gate.io 限流(200 req/10s/IP)。

返回与 quotes.py 统一的行情 schema。Gate tickers 无昨收字段,由
change_percentage 反推：
    prev_close = last / (1 + change_percentage / 100)
"""
import threading
import time

import requests
from requests.adapters import HTTPAdapter

from stockwidget.constants import APP_VERSION

GATE_TICKERS_URL = "https://api.gateio.ws/api/v4/spot/tickers"
GATE_HEADERS = {"User-Agent": f"StockWidget/{APP_VERSION}"}
GATE_TIMEOUT = 5         # 秒(实测全量响应约 0.55s,给足余量)
GATE_CACHE_TTL = 5.0     # 秒：TTL 内复用缓存,请求率约 12 次/分钟

# 常驻 Session：缓存过期后的每次全量请求复用 TCP 连接（避免反复握手/DNS）。
# 仅由行情后台线程调用（同一时刻一个请求），无跨线程并发。
# max_retries=1 容忍服务端断开闲置的 keep-alive 连接。
_GATE_SESSION = requests.Session()
_GATE_SESSION.headers.update(GATE_HEADERS)
_GATE_SESSION.mount("https://", HTTPAdapter(max_retries=1))

# 内置加密货币表：(ticker, 英文名, 中文名)。
# 仅支持 USDT 现货对(BTC_USDT 等)。新增币种在 CRYPTO_ASSETS 与 _CRYPTO_PY 各加一行即可。
CRYPTO_ASSETS = (
    ("BTC", "Bitcoin", "比特币"),
    ("ETH", "Ethereum", "以太坊"),
    ("SOL", "Solana", "索拉纳"),
    ("BNB", "BNB", "币安币"),
    ("XRP", "XRP", "瑞波币"),
    ("DOGE", "Dogecoin", "狗狗币"),
    ("ADA", "Cardano", "艾达币"),
    ("TRX", "TRON", "波场"),
    ("AVAX", "Avalanche", "雪崩协议"),
    ("LINK", "Chainlink", "链链"),
    ("DOT", "Polkadot", "波卡"),
    ("SUI", "Sui", "Sui"),
    ("TON", "Toncoin", "Toncoin"),
    ("LTC", "Litecoin", "莱特币"),
    ("BCH", "Bitcoin Cash", "比特币现金"),
    ("SHIB", "Shiba Inu", "柴犬币"),
    ("UNI", "Uniswap", "Uniswap"),
    ("AAVE", "Aave", "Aave"),
    ("NEAR", "NEAR Protocol", "NEAR 协议"),
    ("APT", "Aptos", "Aptos"),
)

# 中文名拼音(供代码搜索),abbr 直接用 ticker 小写。
_CRYPTO_PY = {
    "BTC": "bitebi", "ETH": "yitaifang", "SOL": "suolana", "BNB": "biananbi",
    "XRP": "ruibobi", "DOGE": "gougoubi", "ADA": "aidabi", "TRX": "bochang",
    "AVAX": "xuebengxieyi", "LINK": "lianlian", "DOT": "boka", "SUI": "sui",
    "TON": "toncoin", "LTC": "laitebi", "BCH": "bitebixianjin",
    "SHIB": "chaigoubi", "UNI": "uniswap", "AAVE": "aave",
    "NEAR": "nearxieyi", "APT": "aptos",
}


def _build_codes() -> dict:
    """把币表构造成与市场代码表同构的搜索/自选元数据 dict。

    结构对齐 code_search.normalize_stock_entry 的字段：key/market/code/name/type/py/abbr/name_en。
    """
    codes = {}
    for ticker, name_en, name_cn in CRYPTO_ASSETS:
        code = ticker.lower()
        key = f"crypto{code}"
        codes[key] = {
            "key": key,
            "code": code,
            "market": "crypto",
            "type": "币",
            "name": f"{name_cn} {ticker}",
            "name_en": name_en,
            "py": _CRYPTO_PY.get(ticker, ""),
            "abbr": code,
        }
    return codes


CRYPTO_CODES = _build_codes()

# ticker 白名单映射：BTC -> instrument,防手写配置请求任意币对。
_TICKER_INSTRUMENTS = {
    str(info["code"]).upper(): info for info in CRYPTO_CODES.values()
}

_Z5 = (0, 0, 0, 0, 0)   # 空五档(Gate tickers 无盘口)


def _as_float(value) -> float:
    """把 Gate 返回的字符串数字转为 float；空串/非法值按 0 处理。"""
    try:
        return float(value) if value not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _as_int(value) -> int:
    try:
        return int(_as_float(value))
    except (OverflowError, ValueError):
        return 0


def _new_crypto_entry(instrument: dict, last: float, prev_close: float,
                      high: float, low: float, vol: float, amt: float) -> dict:
    """按统一 schema 构造加密行情条目(字段契约同 quotes.py _new_entry)。"""
    return {
        "name": str(instrument.get("name", "") or ""),
        "opening_price": prev_close,          # tickers 无今开,用反推昨收占位
        "prev_close": prev_close,
        "current_price": last,
        "high_price": high,
        "low_price": low,
        "deals_vol": _as_int(vol),
        "deals_amt": _as_float(amt),
        "purchaser_vol": list(_Z5),
        "purchaser_price": list(_Z5),
        "seller_vol": list(_Z5),
        "seller_price": list(_Z5),
        "date": "",
        "time": "",
    }


def _parse_gate_ticker(raw: dict, instrument: dict) -> dict | None:
    """把 Gate ticker JSON 映射到统一 schema；关键字段非法时返回 None 跳过。"""
    last = _as_float(raw.get("last"))
    if not last:
        return None
    change_pct = _as_float(raw.get("change_percentage"))
    base = 1.0 + change_pct / 100.0
    # 反推昨收；涨跌幅 -100% 等畸形值守卫：昨收回退为现价(涨跌归零而非畸形)
    prev_close = last / base if abs(base) > 1e-9 else last
    return _new_crypto_entry(
        instrument,
        last=last,
        prev_close=prev_close,
        high=_as_float(raw.get("high_24h")),
        low=_as_float(raw.get("low_24h")),
        vol=raw.get("base_volume"),   # 币本位成交量
        amt=raw.get("quote_volume"),  # USDT 成交额
    )


# ---------------- 批量请求 + TTL 缓存 ----------------

_gate_cache = {"ts": 0.0, "pairs": {}}
_gate_lock = threading.Lock()


def _invalidate_cache():
    with _gate_lock:
        _gate_cache["ts"] = 0.0
        _gate_cache["pairs"] = {}


def _fetch_usdt_pairs() -> dict:
    """拉取全部 USDT 现货对 ticker(单次批量请求),TTL 内复用缓存。

    pairs: {"BTC_USDT": raw_json, ...}。失败时清缓存(便于下轮立即重试)并抛异常。
    """
    now = time.monotonic()
    if _gate_cache["pairs"] and now - _gate_cache["ts"] < GATE_CACHE_TTL:
        return _gate_cache["pairs"]
    try:
        response = _GATE_SESSION.get(GATE_TICKERS_URL, timeout=GATE_TIMEOUT)
        response.raise_for_status()
        pairs = {}
        for item in response.json() or []:
            pair = str(item.get("currency_pair", "") or "")
            if pair.endswith("_USDT"):
                pairs[pair] = item
    except Exception:
        _invalidate_cache()
        raise
    with _gate_lock:
        _gate_cache["ts"] = time.monotonic()
        _gate_cache["pairs"] = pairs
    return pairs


def request_gateio(instruments: dict[str, dict]) -> dict:
    """Gate.io 实时行情。输入输出均以 watchlist key(cryptoBTC 小写)为索引。

    仅处理 market=="crypto" 且命中内置白名单的条目,其余静默跳过。
    """
    data = {}
    if not instruments:
        return {}
    requested = {}
    for key, instrument in instruments.items():
        if str(instrument.get("market", "") or "").strip().lower() != "crypto":
            continue
        code = str(instrument.get("code", "") or "").strip().upper()
        info = _TICKER_INSTRUMENTS.get(code)
        if info is not None:
            requested[str(key).lower()] = info
    if not requested:
        return {}
    pairs = _fetch_usdt_pairs()
    for key, info in requested.items():
        ticker = str(info["code"]).upper()
        raw = pairs.get(f"{ticker}_USDT")
        if raw is None:
            continue
        entry = _parse_gate_ticker(raw, info)
        if entry is not None:
            data[key] = entry
    return data
