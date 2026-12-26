"""招生监测回归：跨年页面、归档完整性、候选复采和访问受限。"""
import gzip
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

from scraper.programs import monitor_admissions as monitor


class TwenteIntakeTest(unittest.TestCase):
    def test_2027_nationality_and_fee_groups(self):
        """荷兰学费是欧元年费；两组均须在边界日前提交完整申请。"""
        source = monitor.ROOT / "u_university_of_twente" / "projects.json"
        projects = json.loads(source.read_text(encoding="utf-8"))
        cs = next(p for p in projects if p["project_id"] == "u_university_of_twente_main_comp_sci")
        fall = next(c for c in cs["admission_cycles"] if c["cycle_id"] == "27fall")
        deadlines = [t for t in fall["timelines"] if t["event"] == "application_deadline"]
        self.assertEqual({d["applicant_group"]: d["date"] for d in deadlines}, {
            "non_eu_eea": "2027-05-01", "eu_eea": "2027-07-01",
        })
        self.assertTrue(all(d["before_date"] and "此日前提交" in d["round"] for d in deadlines))
        self.assertEqual({
            fee["applicant_group"]: (fee["currency"], fee["amount"], fee["period"])
            for fee in fall["fees"] if fee["type"] == "tuition"
        }, {
            "non_eu_eea": ("EUR", "22320", "per_year"),
            "eu_eea": ("EUR", "2771", "per_year"),
        })


class AdmissionMonitorTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name) / "u_example" / "raw"
        self.archive = self.folder / "27fall" / "src_sample.html.gz"
        self.archive.parent.mkdir(parents=True)
        self.content = b"<h2>Autumn 2027</h2>Application deadline: <b>15&nbsp;January</b>"
        self.archive.write_bytes(gzip.compress(self.content))
        self.page = {
            "source_id": "src_sample",
            "url": "https://www.uu.se/en/study/",
            "anchor": "Autumn 2027",
            "markers": {"deadline": ["Application deadline: 15 January"]},
            "content_hash": monitor.digest(self.content),
        }

    def test_previous_intake_and_scripts_do_not_mask_changes(self):
        self.assertEqual(monitor.missing_fields(self.page, self.content), [])
        other = {**self.page, "title": "Computer Science"}
        self.assertEqual(monitor.missing_fields(other, self.content), ["title"])
        old = self.content.replace(b"2027", b"2026")
        new = self.content.replace(b"15", b"17")
        script = b"<script>Application deadline: 15 January</script>"
        self.assertEqual(monitor.missing_fields(self.page, old + new + script), ["deadline"])
        self.assertEqual(monitor.missing_fields(self.page, old), ["deadline"])

    def test_replay_checks_original_bytes(self):
        self.assertEqual(monitor.check_page(self.folder, self.page)["status"], "matched")
        # 锚点仍匹配，也不能放过被替换的快照。
        self.archive.write_bytes(gzip.compress(self.content + b" "))
        self.assertEqual(monitor.check_page(self.folder, self.page)["status"], "error")

    def test_docx_body_and_registration_number(self):
        """段内拆分的学位名可复原，批注和其他记录不能冒充本条登记。"""
        data = io.BytesIO()
        with ZipFile(data, "w") as doc:
            doc.writestr("word/document.xml", """
                <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
                  <w:body><w:tbl><w:tr><w:tc>
                    <w:p><w:r><w:t>Civil </w:t></w:r><w:r><w:t>Engineering</w:t></w:r></w:p>
                    <w:p><w:r><w:t>15/002969/L6</w:t></w:r></w:p>
                  </w:tc></w:tr></w:tbl></w:body>
                </w:document>""")
            doc.writestr("word/comments.xml", "<text>IELTS 6</text>")
        url = "https://www.hkqr.gov.hk/HKQR/enquirePublishedQr.do?qr_reg_no=15/002969/L6&action_type=exportDocx"
        content = data.getvalue()
        page = dict(self.page, url=url, content_type=monitor.DOCX, content_hash=monitor.digest(content),
                    anchor="", markers={"degree": ["Civil Engineering"]})
        self.archive.with_name("src_sample.docx.gz").write_bytes(gzip.compress(content))
        self.assertEqual(monitor.check_page(self.folder, page)["status"], "matched")
        self.assertEqual(monitor.visible_text(page, content), "civil engineering 15/002969/l6")
        with self.assertRaisesRegex(ValueError, "登记号"):
            monitor.visible_text(dict(page, url=url.replace("002969", "002968")), content)
        with self.assertRaisesRegex(ValueError, "DOCX"):
            monitor.visible_text(page, b"<html>not a document</html>")
        with patch.object(monitor, "fetch", return_value=(content, url)) as fetch:
            result = monitor.check_page(self.folder, page, self.folder / "new")
            self.assertEqual(result["status"], "matched")
            fetch.assert_called_once_with(url, expected_type="docx")

    def test_only_opted_in_uva_answers_are_read(self):
        payload = b'<script type="application/json" id="__NUXT_DATA__">["Entry <b>criteria</b>",42]</script>'
        payload += b'<script>Application deadline: 15 January</script>'
        page = dict(self.page, url="https://www.uva.nl/en/masters/")
        self.assertEqual(monitor.visible_text(page, payload), "")
        self.assertEqual(monitor.visible_text(dict(self.page, nuxt_data=True), payload), "")
        self.assertEqual(monitor.visible_text(dict(page, nuxt_data=True), payload), "entry criteria")
        mba = dict(page, url="https://abs.uva.nl/programmes/mba/")
        self.assertEqual(monitor.visible_text(mba, payload), "")
        self.assertEqual(monitor.visible_text(dict(mba, nuxt_data=True), payload), "entry criteria")

    def test_online_course_only_reads_matching_hw_requirements(self):
        url = "https://www.hw.ac.uk/online/study/postgraduate/mba"
        page = dict(self.page, url=url, hw_online=True)
        panel = {"content": [{"copy": [{"value": "Honours <b>degree</b>"}]}],
                 "englishLanguageRequirements": {"intro": "English", "minimumReq": {
                     "ielt": "IELTS 6.0", "requirement": "minimum 5.5"}}}
        course = {"hero": {"share": {"url": url}}, "entryRequirements": {"content": panel}}
        data = {"routing": {"mappedEntry": course}, "other": "IELTS 8", "missing": None}
        text = json.dumps(data, separators=(",", ":")).replace(":null", ":undefined")
        prefix = "window.USE_IDP = false; window.__USE_HYDRATE__ = true; window.REDUX_DATA = "
        payload = f"<script>{prefix}{text}</script>".encode()
        self.assertEqual(monitor.visible_text(page, payload), "honours degree english ielts 6.0 minimum 5.5")
        self.assertEqual(monitor.visible_text(dict(page, hw_online=False), payload), "")
        self.assertEqual(monitor.visible_text(dict(self.page, hw_online=True), payload), "")
        self.assertEqual(monitor.visible_text(page, b"<template>" + payload + b"</template>"), "")
        with self.assertRaisesRegex(ValueError, "归档地址不符"):
            monitor.visible_text(dict(page, url=url + "-other"), payload)

    def test_hull_ielts_is_bound_to_one_international_course(self):
        data = [{"_1": 2}, "entryRequirements", {"_3": 4, "_5": 6},
                "internationalApply", True, "ieltsRequirements", "IELTS 6.5", "IELTS 8"]

        def script():
            chunk = json.dumps(json.dumps(data))
            return f"<script>window.__reactRouterContext.streamController.enqueue({chunk});</script>".encode()

        page = dict(self.page, url="https://www.hull.ac.uk/course", hull_course=True)
        self.assertEqual(monitor.visible_text(page, script()), "ielts 6.5")
        self.assertEqual(monitor.visible_text(dict(page, hull_course=False), script()), "")
        self.assertEqual(monitor.visible_text(dict(self.page, hull_course=True), script()), "")
        self.assertEqual(monitor.visible_text(page, script() * 2), "")
        self.assertEqual(monitor.visible_text(page, b"<template>" + script() + b"</template>"), "")
        data[2]["_5"] = -1
        self.assertEqual(monitor.visible_text(page, script()), "")

    def test_only_frankfurt_accordion_text_is_replayed(self):
        template = "spa-lm:components/accordionItemCopyButton"
        section = {"accordionItems": {
            "0": {"mgnl:template": template, "text": "<b>Physik</b>"},
            "1": {"mgnl:template": template, "text": "$34"},
            "2": {"mgnl:template": "other", "text": "ignored"},
        }}
        # 长段落长度按 UTF-8 字节数计算，不能把后续脚本也读进来。
        stream = '34:T7,Prüfen\n9:' + json.dumps(section, separators=(",", ":"))
        payload = "".join(f"<script>self.__next_f.push({json.dumps([1, part])})</script>"
                          for part in (stream[:35], stream[35:])).encode()
        page = dict(self.page, url="https://www.uni-frankfurt.de/")
        self.assertEqual(monitor.visible_text(page, payload), "")
        self.assertEqual(monitor.visible_text(dict(self.page, next_accordion=True), payload), "")
        self.assertEqual(monitor.visible_text(dict(page, next_accordion=True), payload), "physik prüfen")

    def test_catalog_must_still_link_to_the_same_programme(self):
        page = dict(self.page, catalog_href="/programme/a")
        link = b'<a href="/programme/a">MSc</a>'
        self.assertEqual(monitor.missing_fields(page, self.content + link), [])
        for other in (b"<template>" + link + b"</template>", b"<script>" + link + b"</script>",
                      link.replace(b"/a", b"/b")):
            self.assertEqual(monitor.missing_fields(page, self.content + other), ["project.url"])
        page["catalog_href"] = ["/programme/a", "/programme/b"]
        self.assertEqual(monitor.missing_fields(page, self.content + link), ["project.url"])

    def test_rwth_public_pdf_replay(self):
        """在全库回放前，用亚琛工大的公开简章验证 AES PDF 能读取并匹配学术条件。"""
        folder = monitor.ROOT / "u_rwth_aachen_university" / "raw"
        pages = json.loads((folder / "27fall_evidence.json").read_bytes())["pages"]
        page = next(p for p in pages if p["source_id"] == "src_27_map_rrw6p")
        self.assertIn("academic", page["markers"])
        result = monitor.check_page(folder, page)
        self.assertEqual(result["status"], "matched", result)

    def test_pdf_catalogue_replays_uri_annotations(self):
        from pypdf import PdfWriter
        from pypdf.annotations import Link
        from pypdf.generic import NameObject

        url = "https://www.uu.se/masters"
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.add_annotation(0, Link(rect=(0, 0, 10, 10), url=url))
        # 即使另一条动作含有同名 URI 字段，也不把脚本动作视作链接。
        other = Link(rect=(10, 10, 20, 20), url=url + "-old")
        other["/A"][NameObject("/S")] = NameObject("/JavaScript")
        writer.add_annotation(0, other)
        buf = io.BytesIO()
        writer.write(buf)
        hrefs = set()
        self.assertEqual(monitor.visible_text({"content_type": "application/pdf"},
                                             buf.getvalue(), hrefs=hrefs), "")
        self.assertEqual(hrefs, {url})

    def test_sitemap_uses_only_webpage_locations(self):
        url = "https://www.hu-berlin.de/study/master?a=1&b=2"
        content = (b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:i="urn:i">'
                   b'<!-- <url><loc>other</loc></url> --><url>'
                   b'<loc>https://www.hu-berlin.de/study/master?a=1&amp;b=2</loc>'
                   b'<i:image><i:loc>image</i:loc></i:image></url></urlset>')
        page = dict(sitemap=True, catalog_href=url, markers={"programme": [url]})
        self.assertEqual(monitor.sitemap_links(content), {url})
        self.assertEqual(monitor.missing_fields(page, content), [])
        self.assertEqual(monitor.missing_fields(dict(page, catalog_href=url+"0"), content), ["project.url"])
        for invalid in (b'<!DOCTYPE urlset>' + content, b'<sitemapindex/>', b'<urlset>'):
            with self.assertRaises(ValueError):
                monitor.sitemap_links(invalid)

        # XML 只对明确标记的目录开放，普通招生网页不接受 XML 响应。
        with patch.object(monitor, "build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.headers.get_content_type.return_value = "application/xml"
            response.read.return_value = content
            response.geturl.return_value = self.page["url"]
            with self.assertRaisesRegex(ValueError, "响应类型不符"):
                monitor.fetch(self.page["url"])
            record = {**self.page, **page}
            record.pop("anchor")
            row = monitor.check_page(self.folder, record, self.folder.parent / "candidate")
            self.assertEqual(row["status"], "matched")

    def test_swiss_programme_links_only_its_own_degree(self):
        url = "https://api.studyprogrammes.ch/get_studyprogramme_details?id=42&language=en"
        target = "https://www.unige.ch/master/"
        data = {"id": 42, "institute": {"name": "Genève"}, "degree_name": "MSc",
                "admission_requirements": "<p>Bachelor</p>", "url": target,
                "other": {"name": "Biology", "url": target + "bio"}}
        content = json.dumps({"data": data}).encode()
        page = dict(url=url, studyprogrammes=True, catalog_href=target,
                    markers={"programme": ["Genève", "MSc", "Bachelor"]})
        self.assertEqual(monitor.missing_fields(page, content), [])
        self.assertEqual(monitor.missing_fields(dict(page, catalog_href=target + "bio"), content),
                         ["project.url"])
        self.assertNotIn("biology", monitor.visible_text(page, content))
        for other in (url.replace("42", "43"), url.replace(".ch/", ".org/")):
            with self.assertRaises(ValueError):
                monitor.visible_text(dict(page, url=other), content)

    def test_nairobi_only_allows_stray_nbsp(self):
        page = {"url": "https://application.uonbi.ac.ke/index.php/CourseApplication/"}
        html = "硕士".encode() + b"\xa0MBA"
        self.assertEqual(monitor.visible_text(page, html), "硕士 mba")
        with self.assertRaises(UnicodeError):
            monitor.visible_text(page, html + b"\xff")
        with self.assertRaises(UnicodeError):
            monitor.visible_text(self.page, html)

    def test_handbook_binds_entry_text_to_course_year(self):
        course = {"implementation_year": "2027", "title": "MSc",
                  "course_offering_notes": "<p>Online only</p>",
                  "offering_loc_mode": [{"status": "Teach out from 2024", "other": "ignored"}],
                  "yearSwitcher": ["old score"], "entry_requirements": [
                      {"description": "<p>Honours degree</p>", "statement": "template text"}]}
        data = json.dumps({"props": {"pageProps": {"pageContent": course}}})
        payload = f'<script type="application/json" id="__NEXT_DATA__">{data}</script>'.encode()
        url = "https://handbook.latrobe.edu.au/courses/2027/SMSR"
        self.assertEqual(monitor.visible_text(dict(url=url), payload), "")
        self.assertEqual(monitor.visible_text(dict(self.page, next_handbook=True), payload), "")
        self.assertEqual(monitor.visible_text(dict(url=url, next_handbook=True), payload),
                         "2027 msc honours degree online only teach out from 2024")
        with self.assertRaisesRegex(ValueError, "年份"):
            monitor.visible_text(dict(url=url.replace("2027", "2026"), next_handbook=True), payload)

    def test_candidate_cannot_overwrite_published_archive(self):
        candidate = self.folder.parent / "candidate"
        new = self.content.replace(b"15", b"17")
        with patch.object(monitor, "fetch", return_value=(new, self.page["url"])):
            change = monitor.check_page(self.folder, self.page, candidate)
            self.assertEqual(change["status"], "changed")
            self.assertEqual(change["missing"], ["deadline"])
            self.assertEqual(monitor.check_page(self.folder, self.page, candidate)["status"], "error")
        self.assertEqual(gzip.decompress(self.archive.read_bytes()), self.content)
        self.assertEqual(gzip.decompress((candidate / "u_example" / self.archive.name).read_bytes()), new)

    def test_blocked_is_not_no_change(self):
        denied = HTTPError(self.page["url"], 403, "forbidden", {}, None)
        with patch.object(monitor, "fetch", side_effect=denied):
            row = monitor.check_page(self.folder, self.page, self.folder.parent / "blocked")
        self.assertEqual((row["status"], row["http_status"]), ("blocked", 403))
        for invalid in ("http://www.uu.se/", "https://unrelated.invalid/"):
            with self.assertRaises(ValueError):
                monitor.check_url(invalid)

    def test_live_throttles_each_host_and_stops_on_denial(self):
        """拒绝后不再访问同一主机；另一主机仍逐页核对，并写出所有记录。"""
        archive = self.folder.parent / "live"
        archive.mkdir()
        work = [(self.folder, dict(self.page, source_id=f"src_{i}", url=f"https://{host}/{i}"))
                for i, host in enumerate(["www.uu.se", "www.kth.se", "www.uu.se", "www.kth.se"])]

        def fetch(url):
            if "www.uu.se" in url:
                raise HTTPError(url, 429, "rate limited", {}, None)
            return self.content, url

        with patch.object(monitor, "fetch", side_effect=fetch) as request, patch.object(monitor.time, "sleep") as sleep:
            self.assertEqual(monitor.review_live(work, archive), {"blocked": 2, "matched": 2})
        self.assertEqual(request.call_count, 3)
        sleep.assert_called_once_with(1.2)
        records = [json.loads(line) for line in (archive / "report.jsonl").read_text("utf-8").splitlines()]
        self.assertEqual(len(records), 4)
        self.assertEqual({r["source_id"]: r.get("skipped_after") for r in records if r["status"] == "blocked"},
                         {"src_0": None, "src_2": "src_0"})
