"""CSRankings 使用官方全球 AI 五领域渲染结果，不自行估算分数或合并地区榜。"""
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scraper.rankings.adapter import Adapter, TOP
else:
    from .adapter import Adapter, TOP


def _chrome_headless_shell() -> str:
    configured = os.environ.get("CSRHRS_PATH")
    if configured:
        return configured
    base = Path(os.environ.get("LOCALAPPDATA", ".")) / "ms-playwright"
    candidates = sorted(base.glob("chromium_headless_shell-*/chrome-headless-shell-win64/chrome-headless-shell.exe"))
    chrome = str(candidates[-1]) if candidates else shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome:
        raise RuntimeError("未找到 Chromium，请用 CSRHRS_PATH 指定可执行程序")
    return chrome


def render_dom(url: str) -> bytes:
    """只读取公开页面渲染结果，保留浏览器证书及沙箱检查。"""
    cmd = [_chrome_headless_shell(), "--headless", "--disable-gpu", "--timeout=45000",
           "--virtual-time-budget=25000", "--window-size=1440,8000", "--dump-dom", url]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=75, check=True)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("CSRankings 页面渲染超时") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"CSRankings 浏览器退出码 {exc.returncode}") from exc
    return result.stdout


def _label(dom, element):
    m = re.search(rf'id="{element}"[^>]*>([^<]+)<', dom)
    if not m:
        raise ValueError(f"CSRankings 缺少渲染字段 {element}")
    return m[1].strip()


class CSRankings(Adapter):
    source = "csrankings"
    endpoint = "https://csrankings.org/#/index?ai&vision&mlmining&nlp&inforet&world"
    pagination_strategy = "world-dom"

    def fetch(self, capture):
        return capture.render(self.endpoint, "world.html")

    def parse(self, payload):
        # CS 的年份指官方查询区间的末年，并非年度榜单的发布日期。
        self.year = int(_label(payload, "year-display-to"))
        start = int(_label(payload, "year-display-from"))
        region = _label(payload, "region-selected-text").lower()
        if region not in ("the world", "world") or self.year - start != 10:
            raise ValueError("CSRankings 不是官方默认年份区间的全球视图")
        result = []
        for row in re.findall(r'<tr[^>]*>\s*<td class="rank-cell">(.*?)</tr>', payload, re.S)[:TOP]:
            text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", row)).split())
            values = re.fullmatch(r"(\d+)\s+[►▶]\s+(.+?)\s+(\d+\.\d+)\s+\d+", text)
            flag = re.search(r'<img\b[^>]*title="([^"]+)"[^>]*src="/flags/[a-z]+\.png"', row, re.I)
            if not values or not flag:
                raise ValueError("CSRankings 行缺少机构名、名次、分数或国家")
            result.append({"rank": int(values[1]), "name": values[2], "country": html.unescape(flag[1]),
                           "score": float(values[3])})
        return result


def scrape(output_dir):
    """兼容旧入口；不再以分片或局部表格覆盖全球榜。"""
    from scraper.rankings.refresh import check_source
    return check_source("csrankings")


if __name__ == "__main__":
    raise SystemExit(int(scrape(None)["fallback"]))
