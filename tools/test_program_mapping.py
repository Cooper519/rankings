"""专业映射必须有同校可回放的入口；不得由申请说明猜测截止日期。"""
import gzip
import tempfile
import unittest
from pathlib import Path

from tools import program_mapping as mapping


class ProgramMappingTest(unittest.TestCase):
    def test_scope_requires_a_current_requirement(self):
        old = {"要求适用层级": "校级或平台通用", "要求来源": "https://example.edu/graduate"}
        self.assertEqual(mapping.requirement_scope(old, {"要求来源": ""}), "")
        self.assertEqual(mapping.requirement_scope({}, old), "待核范围")
        self.assertEqual(mapping.requirement_scope(old, old), "校级或平台通用")
        self.assertEqual(mapping.requirement_scope(dict(old, IELTS="7"), dict(old, IELTS="6.5")), "待核范围")
        with self.assertRaisesRegex(ValueError, "未知要求层级"):
            mapping.requirement_scope(dict(old, 要求适用层级="学校"), old)

    def test_registry_is_not_a_university_page(self):
        registry = "https://www.nzqa.govt.nz/qualification/"
        programme = "https://www.aut.ac.nz/course/"
        self.assertEqual(mapping.basis("", ""), "")
        self.assertEqual(mapping.basis(registry, registry), "政府学位登记")
        approval = "https://caqc.alberta.ca/applications-recommendations/recommendations-for-alberta-institutions/"
        self.assertEqual(mapping.basis(approval, approval), "政府学位登记")
        self.assertEqual(mapping.basis(programme, approval), "官方目录直链")
        self.assertEqual(mapping.basis(programme, registry), "官方目录直链")
        self.assertEqual(mapping.basis(programme, programme), "院校或招生平台原件")
        course = "https://search.studyaustralia.gov.au/course/example"
        self.assertEqual(mapping.basis(course, course), "政府课程目录")
        self.assertEqual(mapping.basis(programme, course), "官方目录直链")
        course = "https://discoveruni.gov.uk/course-details/10007784/UMPLIF000118/Full-time/"
        self.assertEqual(mapping.basis(course, course), "政府课程目录")
        self.assertEqual(mapping.basis(programme, course), "官方目录直链")
        course = "https://www.studyinkorea.go.kr/ko/search/universityInfo.do?school=1"
        self.assertEqual(mapping.basis(course, course), "政府课程目录")
        self.assertEqual(mapping.basis(programme, course), "官方目录直链")
        document = "https://www.studyinkorea.go.kr/attach/download.do?file=1"
        self.assertEqual(mapping.basis(document, document), "院校或招生平台原件")
        accreditation = "https://www.engc.org.uk/course"
        self.assertEqual(mapping.basis(accreditation, accreditation), "法定专业认证")
        self.assertEqual(mapping.basis(programme, accreditation), "官方目录直链")
        accreditation = "https://antrag.akkreditierungsrat.de/entscheidung.pdf"
        self.assertEqual(mapping.basis(accreditation, accreditation), "法定专业认证")
        accreditation = "https://www.caa.ae/Pages/Programs/Details.aspx?GUID=256"
        self.assertEqual(mapping.basis(accreditation, accreditation), "法定专业认证")
        self.assertEqual(mapping.basis(programme, accreditation), "官方目录直链")
        accreditation = "https://www.gtcs.org.uk/education/med"
        self.assertEqual(mapping.basis(accreditation, accreditation), "法定专业认证")
        self.assertEqual(mapping.basis(programme, accreditation), "官方目录直链")

    def test_recognition_does_not_imply_course_accreditation(self):
        school = "https://www.boa.gov.sg/register/recognised-schools/"
        nursing = "https://www.snb.gov.sg/for-professionals/becoming-a-nurse-or-midwife/accredited-nursing-programmes/"
        shared = "https://isomer-user-content.by.gov.sg/77/other.pdf"
        self.assertEqual(mapping.basis(school, school), "法定资历认可")
        self.assertEqual(mapping.basis(nursing, nursing), "法定专业认证")
        self.assertEqual(mapping.basis(shared, shared), "院校或招生平台原件")
        self.assertEqual(mapping.basis(school, shared), "官方目录直链")
        directory = "https://static.tn-mbamca.com/docs/TNMBAMCA-ENGINEERING-COLLEGES-BOOKLET-2026.pdf"
        guidelines = "https://static.tn-mbamca.com/docs/MBA_Instructions.pdf"
        self.assertEqual(mapping.basis(directory, directory), "政府课程目录")
        self.assertEqual(mapping.basis(guidelines, guidelines), "院校或招生平台原件")

    def test_identity_and_anchors_do_not_collapse(self):
        with self.assertRaisesRegex(ValueError, "重复"):
            mapping.index([{"id": "a"}, {"id": "a"}], "id")
        source = {"url": "https://www.ug.edu.gh/programme-catalogue#Music", "title": "Music"}
        pages = [(source, False, Path("archive"))]
        self.assertEqual(mapping.location(source["url"], pages, "", 4)[:2], ("共用官方网页", "Music"))
        with self.assertRaisesRegex(ValueError, "无同址归档"):
            mapping.location(source["url"].replace("Music", "Nursing"), pages, "", 4)

    def test_docx_register_is_not_a_university_catalogue(self):
        url = "https://www.hkqr.gov.hk/HKQR/enquirePublishedQr.do?qr_reg_no=15/002969/L6&action_type=exportDocx"
        pages = [({"url": url, "title": "登记"}, False, Path("record.docx.gz"))]
        self.assertEqual(mapping.location(url, pages, "", 1)[0], "官方文件 DOCX")
        self.assertEqual(mapping.basis(url, url), "政府学位登记")
        with self.assertRaisesRegex(ValueError, "无目录直链"):
            mapping.location("https://example.edu/master", pages, url, 1)

    def test_direct_link_requires_exact_href_in_the_directory(self):
        catalog = "https://www.dcu.ie/courses"
        course = "https://www.dcu.ie/courses/msc-finance"
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "file.gz"
            path.write_bytes(gzip.compress(b'<a href="/courses/msc-finance">Finance</a>'
                                           b'<script>"/courses/msc-finance-0"</script>'))
            pages = [({"url": catalog, "title": "Courses"}, False, path)]
            self.assertEqual(mapping.location(course, pages, catalog, 1)[0], "目录直链，详情待核")
            with self.assertRaisesRegex(ValueError, "无目录直链"):
                mapping.location(course + "-0", pages, catalog, 1)

    def test_sitemap_is_a_directory_not_a_programme(self):
        catalog = "https://www.hu-berlin.de/sitemap.xml"
        course = "https://www.hu-berlin.de/study/master"
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "file.gz"
            path.write_bytes(gzip.compress(f"<urlset><url><loc>{course}</loc></url></urlset>".encode()))
            pages = [({"url": catalog, "title": "Studium", "sitemap": True}, False, path)]
            self.assertEqual(mapping.location(course, pages, catalog, 1)[0], "目录直链，详情待核")
            with self.assertRaisesRegex(ValueError, "无同址归档"):
                mapping.location(catalog, pages, catalog, 1)

    def test_only_published_application_dates_and_populated_requirements_count(self):
        p = {"id": "old", "requirements": {"ielts": None, "gpa": None}, "materials": [],
             "requirementNotes": "需要英语证明", "deadlines": [],
             "timeline": [{"event": "document_deadline", "dateType": "exact"}]}
        self.assertEqual(mapping.admissions(p)["补录结果"], "仍缺两项")
        p.update(requirementSourceUrls={"language": "https://example.edu/english"},
                 requirements={"ielts": "6.5"},
                 deadlines=[{"applicantGroup": "All", "date": "2027-01-31", "beforeDate": True}])
        with self.assertRaisesRegex(ValueError, "缺少投递"):
            mapping.admissions(p)
        p["timeline"].extend([
            {"event": name, "dateType": kind, "verificationStatus": status, "sourceUrl": url}
            for name, kind, status, url in (
                ("application_window", "exact", "needs_review", "https://example.edu/open"),
                ("window", "range", "rejected", "https://example.edu/old"),
                ("application_period", "range", "needs_review", "https://example.edu/apply"),
            )])
        result = mapping.admissions(p)
        self.assertEqual(result["精确日期来源"], "https://example.edu/apply")
        self.assertEqual(result["补录结果"], "两项已补")
        self.assertEqual(result["要求来源"], "https://example.edu/english")
        self.assertEqual(result["精确投递日与适用人群"], "2027-01-31 前 · 全部申请人")
        self.assertEqual(mapping.safe("  =1"), "'  =1")

    def test_distinct_applicants_remain_separate_on_the_same_date(self):
        self.assertEqual(mapping.round_label({"rawApplicantGroup": "belgian_degree",
                                              "round": "比利时学历，须核对文凭类型"}), "比利时学历，须核对文凭类型")
        p = {"id": "abp", "requirements": {}, "materials": [],
             "timeline": [{"event": "application_deadline", "dateType": "exact",
                           "verificationStatus": "needs_review", "sourceUrl": "https://example.edu/abp"}],
             "deadlines": [{"date": "2027-05-01", "applicantGroup": "Unknown", "rawApplicantGroup": group}
                           for group in ("eu_eea", "non_eu_eea", "unknown", "已获居留许可者")]}
        self.assertEqual(mapping.admissions(p)["精确投递日与适用人群"],
                         "2027-05-01 · 欧盟/欧洲经济区 ｜ 2027-05-01 · 非欧盟/欧洲经济区 ｜ "
                         "2027-05-01 · 人群待确认 ｜ 2027-05-01 · 已获居留许可者")
