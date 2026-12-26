"""离线复放已归档的真实榜单，覆盖候选、回退和不可覆盖的证据。"""
from __future__ import annotations

import gzip
import html
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from ..utils import _Resp
from .refresh import ADAPTERS, ROOT, Capture, approve, check_source, replay
from .usnews import USNews


def active(source):
    return json.loads((ROOT / source / "normalized.json").read_bytes())


class RefreshTests(unittest.TestCase):
    def test_replay_published_evidence(self):
        """四个发布批次可直接复放；CS 旧版没有原始 DOM，另用明确标注的样例。"""
        for source in ADAPTERS:
            with self.subTest(source=source):
                folder = ROOT / source
                if source == "csrankings" and not (folder / "manifest.json").exists():
                    continue
                meta = json.loads((folder / "manifest.json").read_bytes())
                adapter = ADAPTERS[source](active(source))
                if "approvedAt" in meta:
                    self.assertEqual(replay(source, (folder / meta["batchManifest"]).parent), adapter.active)
                    continue
                if source == "qs":
                    url = meta["sourceUrl"]
                    responses = [
                        f"<urlset><url><loc>{url}</loc></url></urlset>".encode(),
                        f'<a href="{meta["responseUrl"]}">下载</a>'.encode(),
                        (folder / meta["responseFile"]).read_bytes(),
                    ]
                    capture = Mock()
                    capture.get.side_effect = [_Resp(r, 200) for r in responses]
                    payload = adapter.fetch(capture)
                elif source == "usnews":
                    payload = json.loads((folder / meta["responseFile"]).read_bytes())["pages"]
                else:
                    path = folder / meta["batchManifest"]
                    batch = json.loads(path.read_bytes())
                    raw = (path.parent / batch["response"]["file"]).read_bytes()
                    if batch["response"]["contentEncoding"] == "gzip":
                        raw = gzip.decompress(raw)
                    if source == "arwu":
                        adapter.year = batch["sourceYear"]
                        payload = json.loads(raw)
                    else:
                        payload = raw.decode()
                rows = adapter.normalize(adapter.parse(payload))
                adapter.validate(rows)
                self.assertEqual(rows, adapter.active)

    def test_cs_world_and_short_table(self):
        adapter = ADAPTERS["csrankings"](active("csrankings"))
        dom = (
            '<span id="year-display-from">2016</span><span id="year-display-to">2026</span>'
            '<span id="region-selected-text">the world</span>'
            '<tr><td class="rank-cell">1</td><td>► A &amp; B <img title="China" src="/flags/cn.png"></td>'
            '<td>149.2</td><td>21</td></tr>'
        )
        self.assertEqual(adapter.parse(dom)[0], {"rank": 1, "name": "A & B", "country": "China", "score": 149.2})
        with self.assertRaises(ValueError):
            adapter.parse(dom.replace("the world", "USA"))
        with self.assertRaises(ValueError):
            adapter.validate(adapter.normalize(adapter.parse(dom)))

    def test_usnews_page_identity(self):
        page = {"current_page": 1, "total_count": 900, "items": [{}] * 10}
        state = json.dumps({"global-universities/search/index.js": {"data": page}})
        dom = "<h1>2026-2027 Best Global Universities Rankings</h1>window['__PAGE_CONTEXT_QUERY_STATE__'] = " + state
        adapter = USNews(active("usnews"))
        adapter.check_page(USNews.page(dom), 1)
        with self.assertRaises(ValueError):
            adapter.check_page(USNews.page(dom), 2)
        with self.assertRaises(ValueError):
            adapter.check_page(USNews.page(dom.replace("2026-2027", "2025-2026")), 1)

    def test_reject_ambiguous_identity_and_invalid_rows(self):
        adapter = ADAPTERS["qs"](active("qs"))
        adapter.year = adapter.active_year
        first = adapter.active[0]
        with self.assertRaises(ValueError):
            adapter.normalize([{**first, "country": "Unknown"}])
        for changes in ({"rank": 0}, {"score": float("nan")}, {"year": 2000},
                        {"universityId": adapter.active[1]["universityId"]}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                adapter.validate([{**first, **changes}, *adapter.active[1:]])
        adapter.year -= 1
        with self.assertRaises(ValueError):
            adapter.validate(adapter.active)

    def test_candidate_then_fallback_never_replaces_active(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "arwu" / "normalized.json"
            path.parent.mkdir()
            original = (ROOT / "arwu" / "normalized.json").read_bytes()
            path.write_bytes(original)
            adapter = ADAPTERS["arwu"]

            def fetch(instance, capture):
                instance.year = instance.active_year + 1
                capture.save("https://www.shanghairanking.com/", "raw", b"ok")
                return instance.active

            with patch.object(adapter, "fetch", fetch), patch.object(adapter, "parse", lambda _, rows: rows):
                candidate = check_source("arwu", root)
            self.assertEqual(candidate["status"], "candidate")
            first = (root / candidate["batchManifest"]).parent
            self.assertTrue((first / "top500.normalized.json").exists())
            with self.assertRaises(FileExistsError):
                Capture(first)
            with patch.object(adapter, "fetch", side_effect=TimeoutError("超时")):
                fallback = check_source("arwu", root)
            self.assertTrue(fallback["fallback"])
            self.assertNotEqual(candidate["batchManifest"], fallback["batchManifest"])
            self.assertEqual(json.loads((root / "refresh-status.json").read_bytes())["sources"]["arwu"], fallback)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual((first / "raw").read_bytes(), b"ok")

    def test_approval_replays_evidence_and_refuses_conflicts(self):
        """只在临时目录演练批准、冲突和重复批准；不用网络或真实正式路径。"""
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"GITHUB_ACTIONS": ""}):
            root = Path(tmp) / "rankings"
            folder = root / "csrankings"
            folder.mkdir(parents=True)
            path = folder / "normalized.json"
            rows = active("csrankings")
            year = rows[0]["year"] + 1
            original = json.dumps(rows).encode()
            path.write_bytes(original)
            dom = (f'<span id="year-display-from">{year-10}</span><span id="year-display-to">{year}</span>'
                   '<span id="region-selected-text">the world</span>')
            for row in rows:
                dom += (f'<tr><td class="rank-cell">{row["rank"]}</td><td>► {html.escape(row["name"])} '
                        f'<img title="{row["country"]}" src="/flags/xx.png"></td>'
                        f'<td>{row["score"]:.1f}</td><td>9</td></tr>')
            with patch("scraper.rankings.refresh.render_dom", return_value=dom.encode()):
                result = check_source("csrankings", root)
            batch = (root / result["batchManifest"]).parent
            target = batch / "top500.normalized.json"
            approved = target.read_bytes()
            target.write_bytes(b"[]")
            with self.assertRaises(ValueError):
                approve("csrankings", batch.name, "拒绝篡改", root)
            target.write_bytes(approved)
            path.write_bytes(original + b"\n")
            with self.assertRaises(ValueError):
                approve("csrankings", batch.name, "拒绝过时基线", root)
            path.write_bytes(original)
            aliases = root.parent / "university_aliases.json"
            aliases.write_text(json.dumps({"canonicalById": {rows[1]["universityId"]: rows[0]["universityId"]}}))
            with self.assertRaises(ValueError):
                approve("csrankings", batch.name, "拒绝规范院校重复", root)
            aliases.write_text('{"canonicalById":{}}')
            self.assertEqual(path.read_bytes(), original)
            approve("csrankings", batch.name, "离线演练：已核对来源、年份、口径和院校", root)
            self.assertEqual(path.read_bytes(), approved)
            archive = folder / json.loads((folder / "manifest.json").read_bytes())["batchManifest"]
            self.assertEqual((archive.parent / "previous.json").read_bytes(), original)
            self.assertEqual(replay("csrankings", archive.parent), json.loads(approved))
            with self.assertRaises(ValueError):
                approve("csrankings", batch.name, "拒绝重复批准", root)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(RefreshTests)
    if not unittest.TextTestRunner().run(suite).wasSuccessful():
        raise AssertionError("榜单检查回归失败")


if __name__ == "__main__":
    main()
