"""五榜共享的版次、院校身份和行校验；不负责发布。"""
from __future__ import annotations

import math
import re
from abc import ABC, abstractmethod

from ..utils import slug
from . import arwu, the_rankings


TOP = 500
# 对齐已发布的四榜字段。CS 用官方机构表中的国家名，不改其历史口径。
COUNTRIES = {
    "United States of America": "United States", "China (Mainland)": "China",
    "Republic of Korea": "Korea, South", "South Korea": "Korea, South",
    "Hong Kong SAR, China": "Hong Kong", "China-Hong Kong": "Hong Kong",
    "China-Taiwan": "Taiwan", "China-Macau": "Macau", "Türkiye": "Turkey",
}


class Adapter(ABC):
    """抓取阶段保留来源，解析阶段确认版次；通过校验后才能形成候选。"""

    authentication_mode = "public"
    adapter_version = "1"
    source: str
    endpoint: str
    pagination_strategy: str
    year: int | None = None

    def __init__(self, active: list[dict]):
        self.active = active
        self.active_year = active[0]["year"]

    @abstractmethod
    def fetch(self, capture):
        """经批次记录器访问官方公开页面或下载文件。"""

    @abstractmethod
    def parse(self, payload) -> list[dict]:
        """保留原始顺序与并列名次，不用邻近年份或其他榜单补行。"""

    def normalize(self, rows: list[dict]) -> list[dict]:
        # 仅按完全相同的名称和国家继承已人工维护的 ID，杜绝相似校名误并。
        known = {(r["name"], r["country"]): r["universityId"] for r in self.active}
        ids = {r["universityId"]: (r["name"], r["country"]) for r in self.active}
        out = []
        for row in rows:
            name, country = row["name"].strip(), row["country"].strip()
            if self.source != "csrankings":
                country = COUNTRIES.get(country, country)
            uid = known.get((name, country), slug(name))
            if uid in ids and ids[uid] != (name, country):
                raise ValueError(f"院校身份冲突，需要人工确认：{uid}")
            out.append({"rank": row["rank"], "universityId": uid, "name": name,
                        "country": country, "score": row["score"], "year": self.year})
        return out

    def validate(self, rows: list[dict]) -> None:
        """按源版次校验完整前 500 条。名次可重复、可为区间下界。"""
        if type(self.year) is not int or not self.active_year <= self.year < 2100:
            raise ValueError("未确认官方版次，或来源早于当前快照")
        if len(rows) != TOP:
            raise ValueError(f"应有 {TOP} 条，实际 {len(rows)} 条")
        ids = set()
        previous = 0
        for i, row in enumerate(rows, 1):
            rank, score, uid = row["rank"], row["score"], row["universityId"]
            if row["year"] != self.year or type(rank) is not int or not max(1, previous) <= rank <= i:
                raise ValueError(f"第 {i} 条版次或名次错误")
            if (not row["name"] or not row["country"] or not re.fullmatch(r"u_[\w-]+", uid)
                    or uid in ids):
                raise ValueError(f"第 {i} 条身份缺失或重复")
            if score is None:
                if self.source not in {"arwu", "the"} or rank == 1:
                    raise ValueError(f"第 {i} 条缺少分数")
            elif (type(score) not in (int, float) or not math.isfinite(score)
                  or score < 0 or (self.source != "csrankings" and score > 100)):
                raise ValueError(f"第 {i} 条分数无效")
            ids.add(uid)
            previous = rank


class THE(Adapter):
    source = "the"
    endpoint = the_rankings.LATEST_URL
    pagination_strategy = "next-data"

    def fetch(self, capture):
        return capture.get(self.endpoint, "page.html").text

    def parse(self, payload):
        page = the_rankings.extract_next_data(payload)["props"]["pageProps"]["page"]
        table = page["rankingsTableConfig"]
        self.year = int(table["year"])
        if (table["type"] != "world_university_rankings"
                or page["title"] != f"World University Rankings {self.year}"):
            raise ValueError("THE 标题、榜单类别与表格版次不一致")
        # 只解析官方表的前 500 行；禁止旧解析器跳过坏行再从后方补位。
        rows = table["rankingsData"]["data"][:TOP]
        normalized = the_rankings.normalize_rows({"rankingsData": {"data": rows}}, self.year)
        for row in normalized:
            if row["score"] is None:
                score = rows[row["sourceIndex"]].get("scores_overall")
                if row["rankType"] != "range" or not re.fullmatch(r"\d+(?:\.\d+)?[–-]\d+(?:\.\d+)?", str(score)):
                    raise ValueError("THE 单值分数或区间分数格式错误")
        return normalized


class ARWU(Adapter):
    source = "arwu"
    endpoint = arwu.OFFICIAL_EDITION_URL
    pagination_strategy = "year-picker-api"

    def fetch(self, capture):
        # 旧版页面的年份下拉框也列出新版本；无年份的 /arwu 路径会返回 404。
        index = capture.get(self.endpoint.format(year=self.active_year), "index.html").text
        picker = re.search(r'class="[^"]*is-year-select[^"]*".*?</ul>', index, re.S)
        years = re.findall(r'class="option-content"[^>]*>\s*(20\d\d)\s*<', picker[0]) if picker else []
        if not years:
            raise ValueError("ARWU 页面缺少官方年份选项")
        self.year = max(map(int, years))
        return capture.get(arwu.API.format(year=self.year), "rankings.json").json()

    def parse(self, payload):
        if str(payload.get("code")) != "200":
            raise ValueError("ARWU 未返回成功状态")
        rows = payload["data"]["rankings"][:TOP]
        if any(r.get("subj_code") for r in rows):
            raise ValueError("ARWU 返回了学科榜")
        normalized = arwu.normalize_rows({"data": {"rankings": rows}}, self.year)
        for row in normalized:
            if row["score"] is None and (row["rankUpper"] == row["rankLower"]
                                         or rows[row["sourceIndex"]].get("score") not in (None, "")):
                raise ValueError("ARWU 非区间名次缺少分数或分数格式错误")
        return normalized
