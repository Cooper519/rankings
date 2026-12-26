"""仅使用 U.S. News 当期综合榜公开页面，逐页核对版次、页码和记录数。"""
from __future__ import annotations

import html
import json
import re

from .adapter import Adapter, TOP


class USNews(Adapter):
    source = "usnews"
    endpoint = "https://www.usnews.com/education/best-global-universities/rankings"
    pagination_strategy = "50-pages-of-10"
    heading = re.compile(r"(20\d\d)[–-](20\d\d) Best Global Universities Rankings")
    state = re.compile(r"""window(?:\[['"]__PAGE_CONTEXT_QUERY_STATE__['"]\]|\.__PAGE_CONTEXT_QUERY_STATE__)\s*=\s*""")

    @classmethod
    def page(cls, text):
        """只取综合榜 SSR 状态；不执行网页脚本，不用局部名次代替综合名次。"""
        state = cls.state.search(text)
        title = re.search(r"<h1\b[^>]*>(.*?)</h1>", text, re.S | re.I)
        if not state or not title:
            raise ValueError("U.S. News 缺少标题或公开榜单数据")
        heading = " ".join(html.unescape(re.sub("<[^>]*>", "", title[1])).split())
        obj, _ = json.JSONDecoder().raw_decode(text[state.end():])
        data = next((v["data"] for k, v in obj.items()
                     if k.endswith("global-universities/search/index.js")), None)
        if not data:
            raise ValueError("U.S. News 缺少综合榜查询状态")
        return {"pageHeading": heading, "currentPage": int(data["current_page"]),
                "totalCount": int(data["total_count"]), "items": data["items"]}

    def fetch(self, capture):
        pages = []
        for n in range(1, TOP // 10 + 1):
            page = self.page(capture.get(f"{self.endpoint}?page={n}", f"page-{n:02d}.html").text)
            self.check_page(page, n)
            pages.append(page)
        return pages

    def check_page(self, page, number):
        heading = self.heading.fullmatch(page["pageHeading"])
        if not heading or int(heading[2]) != int(heading[1]) + 1:
            raise ValueError("U.S. News 跨年版次无效")
        year = int(heading[1])
        if self.year is None:
            self.year = year
        if (year != self.year or page["currentPage"] != number or len(page["items"]) != 10
                or page["totalCount"] < TOP or page.get("httpStatus", 200) != 200):
            raise ValueError(f"U.S. News 第 {number} 页版次、状态或记录数不符")

    def parse(self, payload):
        result = []
        seen = set()
        for n, page in enumerate(payload, 1):
            self.check_page(page, n)
            if page["totalCount"] != payload[0]["totalCount"]:
                raise ValueError("U.S. News 各页总条数不一致")
            for item in page["items"]:
                if not item["id"] or item["id"] in seen:
                    raise ValueError("U.S. News 院校来源 ID 缺失或重复")
                seen.add(item["id"])
                ranks = [r["value"] for r in item["ranks"] if r.get("is_ranked")
                         and r["label"] == "Best Global Universities"]
                scores = [s["value"] for s in item["stats"] if s["label"] == "Global Score"]
                if len(ranks) != 1 or len(scores) != 1:
                    raise ValueError("U.S. News 综合排名或分数缺失")
                result.append({"rank": int(ranks[0]), "name": item["name"],
                               "country": item["country_name"], "score": float(scores[0])})
        return result


def scrape(output_dir):
    """兼容旧调用签名，不发布不连续的存档分页。"""
    from .refresh import check_source
    return check_source("usnews")
