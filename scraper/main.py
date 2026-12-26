"""兼容 python scraper/main.py [--source qs]；抓取只产生候选，不覆盖已发布数据。"""
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scraper.rankings.refresh import ADAPTERS, check_source, main

RANKINGS = tuple(ADAPTERS)


def run(source: str) -> None:
    check_source(source)


if __name__ == "__main__":
    raise SystemExit(main())
