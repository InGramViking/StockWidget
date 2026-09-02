# -*- coding: utf-8 -*-
"""行情数值的显示格式化（纯函数，供 UI 层调用）。"""


def format_volume(value: int, lot_size: int = 100) -> str:
    """按市场每手股数换算成交量，并按 万/亿 缩写。"""
    value = int(value / lot_size)
    if value < 1e4:
        return f"{value}"
    if value < 1e8:
        return f"{value / 1e4:.2f}万"
    return f"{value / 1e8:.2f}亿"


def format_amount(value: float) -> str:
    """成交额：按 万/亿/万亿 缩写。"""
    if value < 1e8:
        return f"{value / 1e4:.2f}万"
    if value < 1e12:
        return f"{value / 1e8:.2f}亿"
    return f"{value / 1e12:.2f}万亿"


def crypto_precision(price: float) -> int:
    """加密货币价格自适应精度：

    <0.01 → 8 位小数(如 SHIB)<1 → 6 位，<100 → 3 位，否则 2 位(如 BTC)。
    """
    if price < 0.01:
        return 8
    if price < 1:
        return 6
    if price < 100:
        return 3
    return 2
