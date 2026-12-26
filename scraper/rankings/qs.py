"""通过 QS 官方站点地图发现版次，只接收公开的结果工作簿。"""
from __future__ import annotations

import html
import io
import re
import zipfile
from xml.etree import ElementTree

from .adapter import Adapter, TOP
from .arwu import parse_rank


class QS(Adapter):
    source = "qs"
    endpoint = "https://www.qs.com/sitemap.xml"
    pagination_strategy = "xlsx"
    report = re.compile(
        r"https://www\.qs\.com/insights/qs-world-university-rankings-(20\d\d)-results-table-excel/?"
    )

    def fetch(self, capture):
        index = capture.get(self.endpoint, "sitemap.xml")
        pages = [self.report.fullmatch((loc.text or "").strip())
                 for loc in ElementTree.fromstring(index.text).iterfind(".//{*}loc")]
        reports = {int(m[1]): m[0] for m in pages if m}
        if not reports:
            raise ValueError("QS 站点地图没有世界大学排名结果表")
        self.year = max(reports)
        page = capture.get(reports[self.year], "report.html").text
        links = {html.unescape(u) for u in re.findall(
            r'href=["\'](https://insights\.qs\.com/[^"\'<>]+\.xlsx(?:\?[^"\'<>]*)?)["\']', page, re.I
        ) if str(self.year) in u}
        if len(links) != 1:
            raise ValueError("QS 当年公开 Excel 链接缺失或不唯一")
        return capture.get(links.pop(), "results.xlsx")._decompress()

    def parse(self, payload):
        """按官方表头确认列的位置，避免误读上一年名次。"""
        with zipfile.ZipFile(io.BytesIO(payload)) as doc:
            strings = ["".join(s.itertext()) for s in ElementTree.fromstring(doc.read("xl/sharedStrings.xml"))]
            sheet = ElementTree.fromstring(doc.read("xl/worksheets/sheet1.xml")).find("{*}sheetData")
        rows = []
        for row in sheet[:TOP + 3]:
            cells = {}
            for cell in row.findall("{*}c"):
                raw = cell.findtext("{*}v")
                if raw is not None:
                    cells[cell.get("r").rstrip("0123456789")] = strings[int(raw)] if cell.get("t") == "s" else raw
            rows.append(cells)
        title, edition, columns = rows[:3]
        if (title.get("A") != f"{self.year} QS World University Rankings"
                or edition.get("B") != str(self.year)
                or [columns.get(c) for c in ("B", "D", "E", "AC")] !=
                ["Rank", "Name", "Country/Territory", "Overall SCORE"]):
            raise ValueError("QS 工作簿版次或表头不匹配")
        return [{"rank": parse_rank(c["B"].rstrip("="))[1], "name": c["D"],
                 "country": c["E"], "score": round(float(c["AC"]), 1)} for c in rows[3:]]


def scrape(output_dir):
    """兼容旧调用签名；不再直接改写前端。"""
    from .refresh import check_source
    return check_source("qs")
