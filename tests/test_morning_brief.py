from types import SimpleNamespace

from morning_call.articles.base import Article
from morning_call.models import NewsItem

from morning_brief.brief import (
    combine_inputs,
    enrich_articles,
    extract_article_text,
    fetch_market_snapshot,
    parse_sina_quote,
    render_market_snapshot,
)


def test_parse_us_index_quote_preserves_source_numbers():
    line = 'var hq_str_gb_inx="标普500指数,7344.7300,0.65,2026-12-01 05:41:45,47.2400,7328.2700";'

    quote = parse_sina_quote("gb_inx", "标普500", line)

    assert quote == {
        "code": "gb_inx",
        "name": "标普500",
        "price": "7344.7300",
        "change": "47.2400",
        "change_pct": "0.65",
        "timestamp": "2026-12-01 05:41:45",
    }


def test_parse_commodity_quote_calculates_percentage_from_previous_close():
    line = ('var hq_str_hf_GC="3651.712,,3652.800,3653.200,3731.300,3634.600,'
            '05:59:59,3668.500,3684.100,0,2,3,2026-12-01,纽约黄金,0";')

    quote = parse_sina_quote("hf_GC", "纽约黄金", line)

    assert quote["price"] == "3651.712"
    assert quote["change"] == "-16.788"
    assert quote["change_pct"] == "-0.46"
    assert quote["timestamp"] == "2026-12-01 05:59:59"


def test_parse_hong_kong_and_european_indices():
    hk_line = ('var hq_str_rt_hkHSI="HSI,恒生指数,22808.020,22694.770,22949.090,'
               '22703.960,22902.430,207.660,0.920,0.000,0.000,319866849.204,'
               '21239588299,0.000,0.000,28056.100,21915.880,2026/11/30,16:09:11";')
    europe_line = ('var hq_str_b_DAX="德国DAX指数,25364.8809,-76.36,-0.30,9/26/2025,'
                   '2025-09-26,2026-12-01,00:29:53,25591.6895";')

    hk = parse_sina_quote("rt_hkHSI", "恒生指数", hk_line)
    europe = parse_sina_quote("b_DAX", "德国DAX", europe_line)

    assert (hk["price"], hk["change"], hk["change_pct"]) == ("22902.430", "207.660", "0.920")
    assert hk["timestamp"] == "2026/11/30 16:09:11"
    assert (europe["price"], europe["change"], europe["change_pct"]) == (
        "25364.8809", "-76.36", "-0.30")
    assert europe["timestamp"] == "2026-12-01 00:29:53"


def test_empty_quote_is_not_rendered_as_market_data():
    assert parse_sina_quote("gb_inx", "标普500", 'var hq_str_gb_inx="";') is None


def test_render_market_snapshot_marks_quote_time_and_source():
    quotes = [{
        "code": "gb_inx", "name": "标普500", "price": "7344.7300",
        "change": "47.2400", "change_pct": "0.65",
        "timestamp": "2026-12-01 05:41:45",
    }]

    text = render_market_snapshot(quotes, ["gb_dji: 请求超时"])

    assert "标普500：7344.7300" in text
    assert "涨跌幅 +0.65%" in text
    assert "涨跌额 +47.2400" in text
    assert "2026-12-01 05:41:45" in text
    assert "gb_dji: 请求超时" in text


def test_fetch_market_snapshot_batches_instruments_and_reports_missing_data(monkeypatch):
    payload = (
        'var hq_str_gb_inx="标普500指数,7344.7300,0.65,2026-12-01 05:41:45,47.2400";\n'
        'var hq_str_gb_dji="";'
    ).encode("gbk")
    calls = []

    class Response:
        content = payload
        encoding = None

        @property
        def text(self):
            return self.content.decode(self.encoding)

        def raise_for_status(self):
            pass

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr("morning_brief.brief.requests.get", get)

    text = fetch_market_snapshot([
        {"code": "gb_inx", "name": "标普500"},
        {"code": "gb_dji", "name": "道琼斯"},
    ])

    assert len(calls) == 1
    assert calls[0][0] == "https://hq.sinajs.cn/list=gb_inx,gb_dji"
    assert "params" not in calls[0][1]
    assert "标普500：7344.7300" in text
    assert "gb_dji: 无数据" in text


def test_fetch_market_snapshot_does_not_invent_data_on_network_failure(monkeypatch):
    def get(*args, **kwargs):
        raise TimeoutError("请求超时")

    monkeypatch.setattr("morning_brief.brief.requests.get", get)

    text = fetch_market_snapshot([{"code": "gb_inx", "name": "标普500"}])

    assert "外盘行情抓取失败" in text
    assert "请求超时" in text


def test_extract_article_text_prefers_main_article_and_removes_navigation():
    html = """
    <html><body><nav>Navigation should not be summarized</nav>
    <article><h1>Fed speech</h1><p>Inflation remains above target.</p>
    <p>Policy will depend on incoming data.</p>
    <script>ignore this script</script></article></body></html>
    """

    text = extract_article_text(html)

    assert "Inflation remains above target." in text
    assert "Policy will depend on incoming data." in text
    assert "Navigation should not" not in text
    assert "ignore this script" not in text


def test_enrich_articles_replaces_short_feed_summary_and_keeps_original_on_failure():
    class Article:
        def __init__(self, url):
            self.url = url
            self.content = "short summary"

    article = Article("https://example.com/research")
    enrich_articles([article], fetch_text=lambda url: "full public research text")
    assert article.content == "full public research text"

    failed = Article("https://example.com/unavailable")

    def fail(url):
        raise TimeoutError("timeout")

    enrich_articles([failed], fetch_text=fail)
    assert failed.content == "short summary"


def test_gather_input_combines_live_sources_and_returns_ids_for_deduplication(monkeypatch, tmp_path):
    from morning_brief.run import gather_input

    cfg = {
        "tz": "Asia/Shanghai",
        "window_hours": 16,
        "markets": [{"code": "gb_inx", "name": "标普500"}],
        "state_file": str(tmp_path / "news-state.json"),
        "digest": {
            "tz": "Asia/Shanghai", "window_hours": 96, "state_file": str(tmp_path / "research-state.json"),
            "per_article_chars": 5000,
        },
    }
    news = NewsItem("东财", "news-1", "2026-12-01 07:00:00", "隔夜美股上涨")
    article = Article(
        id="article-1", account="Federal Reserve", title="Speech",
        content="short", published="2026-12-01 06:00:00", created="2026-12-01 06:00:00",
        url="https://example.com/speech", tag="海外央行",
    )
    monkeypatch.setattr("morning_brief.run.fetch_market_snapshot", lambda markets: "MARKET")
    monkeypatch.setattr("morning_brief.run.run_pipeline", lambda *args, **kwargs: SimpleNamespace(
        buckets={"美股": [news]}, fetched_total=1, new_count=1,
        stats_line=lambda: "东财1条", error_lines=lambda: [],
    ))
    monkeypatch.setattr("morning_brief.run.run_digest_pipeline", lambda *args, **kwargs: SimpleNamespace(
        articles=[article], fetched_total=1,
        stats_line=lambda: "Federal Reserve1篇", error_lines=lambda: [],
    ))

    def enrich(articles):
        articles[0].content = "FULL RESEARCH TEXT"

    monkeypatch.setattr("morning_brief.run.enrich_articles", enrich)

    combined, news_ids, article_ids = gather_input(cfg)

    assert "MARKET" in combined
    assert "隔夜美股上涨" in combined
    assert "FULL RESEARCH TEXT" in combined
    assert news_ids == ["news-1"]
    assert article_ids == ["article-1"]


def test_fetch_only_cli_writes_combined_input_without_calling_llm(monkeypatch, tmp_path, capsys):
    from morning_brief.run import main

    input_path = tmp_path / "combined.md"
    cfg = {
        "tz": "Asia/Shanghai", "news_input_file": str(input_path),
        "state_file": str(tmp_path / "news.json"),
        "buckets": {"order": [], "markets": {}},
        "digest": {"state_file": str(tmp_path / "research.json")},
    }
    monkeypatch.setattr("morning_brief.run.load_config", lambda path: cfg)
    monkeypatch.setattr("morning_brief.run.gather_input", lambda config, replay: (
        "COMBINED INPUT", ["news-1"], ["article-1"]
    ))

    code = main(["--config", "ignored.yaml", "--fetch-only", "--replay"])

    assert code == 0
    assert input_path.read_text(encoding="utf-8") == "COMBINED INPUT"
    assert "COMBINED INPUT" in capsys.readouterr().out
    assert not (tmp_path / "news.json").exists()
    assert not (tmp_path / "research.json").exists()


def test_cli_removes_upstream_a_share_defaults(monkeypatch, tmp_path):
    from morning_brief.run import main

    config_path = tmp_path / "config.yaml"
    config_path.write_text(f"""
news_input_file: {tmp_path / 'combined.md'}
state_file: {tmp_path / 'news.json'}
buckets:
  order: [美股, 其他/公司]
  markets:
    美股: [美股]
digest:
  state_file: {tmp_path / 'research.json'}
""", encoding="utf-8")

    def gather(cfg, replay):
        assert list(cfg["buckets"]["markets"]) == ["美股"]
        return "OK", [], []

    monkeypatch.setattr("morning_brief.run.gather_input", gather)

    assert main(["--config", str(config_path), "--fetch-only", "--replay"]) == 0


def test_combine_inputs_keeps_markets_news_and_research_in_one_brief():
    combined = combine_inputs("MARKET DATA", "NEWS DATA", "RESEARCH DATA")

    assert combined.index("## 外盘行情快照") < combined.index("## 隔夜市场快讯")
    assert combined.index("## 隔夜市场快讯") < combined.index("## 海外机构公开研究")
    assert "MARKET DATA" in combined
    assert "NEWS DATA" in combined
    assert "RESEARCH DATA" in combined
