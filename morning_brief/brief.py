import re
from decimal import Decimal, InvalidOperation

import requests
from bs4 import BeautifulSoup


def parse_sina_quote(code, name, line):
    match = re.search(r'="([^"]*)"', line)
    if not match or not match.group(1):
        return None
    fields = match.group(1).split(",")
    try:
        if code.startswith("gb_"):
            price, change, change_pct = fields[1], fields[4], fields[2]
            timestamp = fields[3]
        elif code.startswith("rt_hk"):
            price, change, change_pct = fields[6], fields[7], fields[8]
            timestamp = f"{fields[17]} {fields[18]}"
        elif code.startswith("b_"):
            price, change, change_pct = fields[1], fields[2], fields[3]
            timestamp = f"{fields[6]} {fields[7]}"
        elif code.startswith("hf_"):
            price = fields[0]
            delta = Decimal(price) - Decimal(fields[7])
            change = f"{delta:.3f}"
            change_pct = f"{delta / Decimal(fields[7]) * 100:.2f}"
            timestamp = f"{fields[12]} {fields[6]}"
        else:
            return None
        Decimal(price)
        Decimal(change_pct)
    except (IndexError, InvalidOperation, ZeroDivisionError):
        return None
    return {
        "code": code,
        "name": name,
        "price": price,
        "change": change,
        "change_pct": change_pct,
        "timestamp": timestamp,
    }


def extract_article_text(html):
    soup = BeautifulSoup(html, "html.parser")
    for element in soup(["script", "style", "nav", "footer", "header", "form", "aside"]):
        element.decompose()
    root = soup.find("article") or soup.find("main") or soup.body or soup
    lines = [line.strip() for line in root.get_text("\n").splitlines() if line.strip()]
    return "\n".join(lines)


def enrich_articles(articles, fetch_text=None):
    for article in articles:
        if not article.url or len(article.content) >= 500:
            continue
        try:
            if fetch_text is None:
                response = requests.get(
                    article.url,
                    headers={"User-Agent": "Mozilla/5.0 (morning research reader)"},
                    timeout=15,
                )
                response.raise_for_status()
                text = extract_article_text(response.text)
            else:
                text = fetch_text(article.url)
            if len(text) > len(article.content):
                article.content = text
        except Exception:
            # RSS 摘要仍然保留；失败时不生成或补写正文。
            continue


def fetch_market_snapshot(instruments, timeout=10):
    if not instruments:
        return render_market_snapshot([], [])
    codes = [item["code"] for item in instruments]
    try:
        response = requests.get(
            f"https://hq.sinajs.cn/list={','.join(codes)}",
            headers={
                "Referer": "https://finance.sina.com.cn",
                "User-Agent": "Mozilla/5.0",
            },
            timeout=timeout,
        )
        response.encoding = "gbk"
        response.raise_for_status()
    except Exception as exc:
        return render_market_snapshot([], [f"外盘行情抓取失败：{exc}"])

    lines = {}
    for line in response.text.splitlines():
        match = re.match(r"var hq_str_([^=]+)=", line)
        if match:
            lines[match.group(1)] = line
    quotes, errors = [], []
    for item in instruments:
        code = item["code"]
        quote = parse_sina_quote(code, item["name"], lines.get(code, ""))
        if quote:
            quotes.append(quote)
        else:
            errors.append(f"{code}: 无数据")
    return render_market_snapshot(quotes, errors)


def _signed(value):
    return value if value.startswith("-") else f"+{value}"


def render_market_snapshot(quotes, errors):
    lines = ["数据来自新浪财经公开行情接口；时间沿用数据源，不能视为交易所官方收盘价。"]
    for quote in quotes:
        lines.append(
            f"- {quote['name']}：{quote['price']}，"
            f"涨跌幅 {_signed(quote['change_pct'])}%，"
            f"涨跌额 {_signed(quote['change'])}"
            f"（行情时间 {quote['timestamp']}）"
        )
    for error in errors:
        lines.append(f"- 行情缺失：{error}")
    if not quotes and not errors:
        lines.append("- 未配置外盘行情。")
    return "\n".join(lines)


def combine_inputs(market_text, news_text, research_text):
    return (
        f"## 外盘行情快照\n\n{market_text}\n\n"
        f"## 隔夜市场快讯\n\n{news_text}\n\n"
        f"## 海外机构公开研究\n\n{research_text}"
    )
