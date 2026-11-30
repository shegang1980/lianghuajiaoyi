import argparse
import logging
import os
import sys
from pathlib import Path

from morning_call.config import load_config
from morning_call.deliver import build_channels, deliver
from morning_call.digest import render_digest_input, run_digest_pipeline
from morning_call.editor import Editor
from morning_call.pipeline import run_pipeline
from morning_call.render import render_input
from morning_call.state import State
from morning_call.timeutil import now

from .brief import combine_inputs, enrich_articles, fetch_market_snapshot


def gather_input(cfg, replay=False):
    market_text = fetch_market_snapshot(cfg.get("markets", []))

    news_state = State(cfg["state_file"])
    news_result = run_pipeline(
        cfg, seen_ids=(set() if replay else news_state.seen())
    )
    news_text = render_input(
        news_result.buckets, cfg["window_hours"], cfg.get("tz"),
        news_result.stats_line(),
    ) if news_result.new_count else "本期没有新增市场快讯。"

    digest_cfg = dict(cfg["digest"])
    digest_cfg["tz"] = cfg.get("tz")
    research_state = State(digest_cfg["state_file"])
    research_result = run_digest_pipeline(
        digest_cfg, seen_ids=(set() if replay else research_state.seen())
    )
    enrich_articles(research_result.articles)
    research_text = render_digest_input(
        research_result.articles, digest_cfg["per_article_chars"],
        cfg.get("tz"), research_result.stats_line(),
    ) if research_result.articles else "本期没有新增公开研究文章，不得据此编造机构观点。"

    news_ids = [item.id for items in news_result.buckets.values() for item in items]
    article_ids = [article.id for article in research_result.articles]
    return combine_inputs(market_text, news_text, research_text), news_ids, article_ids


def main(argv=None):
    parser = argparse.ArgumentParser(description="外盘行情与海外机构公开研究晨报")
    parser.add_argument("--config", default=str(Path(__file__).with_name("config.yaml")))
    parser.add_argument("--fetch-only", action="store_true", help="只采集并保存合并输入")
    parser.add_argument("--no-send", action="store_true", help="生成并保存晨报，但不外发")
    parser.add_argument("--replay", action="store_true", help="忽略去重状态，且不更新状态")
    parser.add_argument("--reuse-input", action="store_true", help="复用上次的合并输入重试成稿")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    cfg = load_config(args.config)
    for default_market in ("A股", "H股/港股"):
        if default_market not in cfg["buckets"]["order"]:
            cfg["buckets"]["markets"].pop(default_market, None)
    input_path = Path(cfg["news_input_file"])
    if args.reuse_input:
        if not input_path.exists():
            logging.error("没有可复用的输入文件：%s", input_path)
            return 2
        combined = input_path.read_text(encoding="utf-8")
    else:
        try:
            combined, news_ids, article_ids = gather_input(cfg, replay=args.replay)
        except Exception as exc:
            logging.error("采集失败：%s", exc)
            return 2
        input_path.parent.mkdir(parents=True, exist_ok=True)
        input_path.write_text(combined, encoding="utf-8")
        if not args.replay:
            for state_path, ids in (
                (cfg["state_file"], news_ids),
                (cfg["digest"]["state_file"], article_ids),
            ):
                state = State(state_path)
                state.add(ids)
                state.save()
        logging.info("合并输入已保存：%s", input_path)

    if args.fetch_only:
        print(combined)
        return 0

    key_name = cfg["llm"].get("api_key_env", "LLM_API_KEY")
    if not os.environ.get(key_name):
        logging.error("缺少环境变量 %s；原始输入已保留，可配置后使用 --reuse-input", key_name)
        return 3
    try:
        brief = Editor(cfg["llm"], tz=cfg.get("tz")).edit(combined)
    except Exception as exc:
        logging.error("LLM 成稿失败：%s；可使用 --reuse-input 重试", exc)
        return 3

    day = now(cfg.get("tz")).strftime("%Y-%m-%d")
    archive = Path(cfg["brief_dir"]) / f"{day}.md"
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.write_text(brief, encoding="utf-8")
    logging.info("晨报已保存：%s", archive)
    if args.no_send:
        print(brief)
        return 0

    try:
        channels = build_channels(cfg["delivery"], tz=cfg.get("tz"))
    except Exception as exc:
        logging.error("推送通道配置失败：%s", exc)
        return 4
    if not channels:
        print(brief)
        return 0
    results = deliver(channels, brief, {"date": day})
    for result in results:
        logging.info("投递结果：%s", result)
    return 4 if all("FAILED" in result for result in results) else 0


if __name__ == "__main__":
    sys.exit(main())
