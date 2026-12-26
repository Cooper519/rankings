"""Regression tests for the canonical raw -> SQLite -> JSON pipeline."""

from __future__ import annotations

import io
import json
import sqlite3
import tempfile
from contextlib import closing, redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from tools.data_pipeline import PipelineError, RANKING_SOURCES, build_database, export_database, run_all
from tools.program_scope import exclusion_reason
from tools.review_queue import main as review_main, pending


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _fixture(root: Path) -> None:
    package = root / "raw" / "universities" / "u_example"
    _write_json(
        package / "manifest.json",
        {
            "schema_version": 1,
            "package_version": 1,
            "university_id": "u_example",
            "name": "Example University",
            "country": "United Kingdom",
            "website": "https://example.edu/",
            "updated_at": "2026-08-30T10:00:00+00:00",
        },
    )
    _write_json(
        package / "sources.json",
        [
            {
                "source_id": "src_program",
                "url": "https://example.edu/msc-data",
                "source_type": "official_web",
                "retrieved_at": "2026-08-30T09:00:00+00:00",
                "verification_status": "verified",
            }
        ],
    )
    _write_json(package / "reviews.json", [])
    _write_json(
        package / "projects.json",
        [
            {
                "project_id": "u_example_main_data_msc",
                "university_id": "u_example",
                "campus_id": "main",
                "normalized_program_code": "data_msc",
                "name": "MSc Data Science",
                "degree": "MSc",
                "subject": "Computer Science",
                "official_url": "https://example.edu/msc-data",
                "status": "active",
                "verification_status": "verified",
                "admission_cycles": [
                    {
                        "cycle_id": "27fall",
                        "academic_year": 2027,
                        "entry_term": "fall",
                        "status": "current",
                        "verification_status": "verified",
                        "timelines": [
                            {
                                "event": "application_deadline",
                                "date_type": "exact",
                                "date": "2027-01-15",
                                "date_end": None,
                                "applicant_group": "all",
                                "source_id": "src_program",
                                "verification_status": "verified",
                            }
                        ],
                        "requirements": {
                            "language": {
                                "status": "required",
                                "tests": [{"name": "IELTS", "min_score": "7.0"}],
                            },
                            "gre": {"status": "not_required", "min_score": None},
                            "gmat": {"status": "not_required", "min_score": None},
                            "academic": {"status": "required", "description": "2:1 degree"},
                            "source_id": "src_program",
                            "verification_status": "verified",
                        },
                        "fees": [
                            {
                                "fee_type": "tuition",
                                "amount": "25000",
                                "currency": "GBP",
                                "period": "year",
                                "applicant_group": "international",
                                "source_id": "src_program",
                                "verification_status": "verified",
                            }
                        ],
                    }
                ],
            }
        ],
    )

    # An incomplete package must be reported without stopping recoverable data.
    (root / "raw" / "universities" / "u_pending").mkdir(parents=True)

    for source in RANKING_SOURCES:
        _write_json(
            root / "raw" / "rankings" / source / "normalized.json",
            [
                {
                    "rank": 1,
                    "universityId": "u_example",
                    "name": "Example University",
                    "country": "United Kingdom",
                    "score": 99.0,
                    "year": 2026,
                }
            ],
        )
    _write_json(
        root / "raw" / "university_aliases.json",
        {
            "version": 1,
            "canonicalById": {"u_example": "u_example", "u_example_alias": "u_example"},
            "reasonById": {"u_example_alias": "test alias"},
        },
    )

    # This record proves that frontend output is never treated as pipeline input.
    _write_json(
        root / "frontend" / "public" / "data" / "programs.json",
        [{"id": "legacy_only", "universityId": "u_example", "program": "Legacy"}],
    )


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_build_and_export() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        _fixture(root)
        database = root / "normalized" / "rankingselect.sqlite"
        report = build_database(root, database)
        assert report["counts"]["projects"] == 1
        assert report["counts"]["ranking_entries"] == 5
        assert report["issuesBySeverity"]["warning"] >= 4

        with closing(sqlite3.connect(str(database))) as conn:
            assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
            assert conn.execute("SELECT project_id FROM projects").fetchone()[0] == "u_example_main_data_msc"
            assert conn.execute("SELECT COUNT(*) FROM projects WHERE project_id = 'legacy_only'").fetchone()[0] == 0

        generated = root / "generated"
        frontend = root / "frontend" / "public" / "data"
        manifest = export_database(root, database, generated, frontend)
        assert manifest["sourceOfTruth"] == "normalized/rankingselect.sqlite"
        programs = json.loads((frontend / "programs.json").read_text(encoding="utf-8"))
        assert [program["id"] for program in programs] == ["u_example_main_data_msc"]
        assert programs[0]["campusId"] == "main"
        assert programs[0]["deadlines"][0]["date"] == "2027-01-15"
        assert programs[0]["requirements"]["ielts"] == "7.0"
        assert programs[0]["fees"][0]["amount"] == "25000"
        assert programs[0]["fees"][0]["applicantGroup"] == "International"
        assert programs[0]["fees"][0]["rawApplicantGroup"] == "international"
        assert programs[0]["verified"] and programs[0]["cycleId"] == "27fall"
        assert programs[0]["requirementStatus"]["gre"] == "not_required"
        assert manifest["dataTimestamp"] == "2026-08-30T10:00:00+00:00"
        assert (generated / "timelines.json").is_file()
        assert (generated / "validation_issues.json").is_file()
        assert (frontend / "data-manifest.json").is_file()


def test_rebuild_is_deterministic() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        first_root = root / "checkout-a"
        second_root = root / "checkout-b"
        _fixture(first_root)
        _fixture(second_root)
        first = first_root / "normalized" / "rankingselect.sqlite"
        second = second_root / "normalized" / "rankingselect.sqlite"
        build_database(first_root, first)
        build_database(second_root, second)
        assert first.read_bytes() == second.read_bytes()

        generated_a = first_root / "generated"
        generated_b = second_root / "generated"
        frontend_a = first_root / "frontend-output"
        frontend_b = second_root / "frontend-output"
        export_database(first_root, first, generated_a, frontend_a)
        export_database(second_root, second, generated_b, frontend_b)
        assert (generated_a / "data-manifest.json").read_bytes() == (generated_b / "data-manifest.json").read_bytes()
        assert (frontend_a / "programs.json").read_bytes() == (frontend_b / "programs.json").read_bytes()


def test_evidence_and_precision() -> None:
    """开窗、补件和只有月份的日期均不能被展示为精确申请截止。"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _fixture(root)
        package = root / "raw/universities/u_example"
        projects = _read(package / "projects.json")
        cycle = projects[0]["admission_cycles"][0]
        cycle["timelines"][0]["applicant_group"] = None
        source = _read(package / "sources.json")
        source.append({**source[0], "source_id": "src_other", "url": "https://example.edu/language"})
        _write_json(package / "sources.json", source)
        cycle.update(materials=["履历", "推荐信"], material_source_id="src_other")
        cycle["requirements"]["notes"] = "按学历分组，不是所有申请人均需提交。"
        cycle["requirements"]["gre"]["status"] = "optional"
        cycle["requirements"]["language"].update(source_id="src_other", verification_status="needs_review")
        for event, kind, start, end in [
            ("application_deadline", "month", "2027-02", None),
            ("application_deadline", "rolling", None, None),
            ("application_deadline", "unknown", None, None),
            ("application_deadline", "tba", None, None),
            ("application_window", "range", "2026-10-01", "2026-12-31"),
            ("document_deadline", "exact", "2027-03-02", None),
        ]:
            cycle["timelines"].append({**cycle["timelines"][0], "event": event, "date_type": kind,
                                       "date": start, "date_end": end})
        cycle["timelines"][0]["before_date"] = True
        _write_json(package / "projects.json", projects)
        _write_json(root / "raw/rankings/qs/manifest.json", {"capturedAt": "20261028T100648Z"})
        refresh = {"schemaVersion": 1, "sources": {"qs": {"checkedAt": "2031-01-01T00:00:00Z", "status": "fallback"}}}
        _write_json(root / "raw/rankings/refresh-status.json", refresh)
        manifest = run_all(root, strict=True)
        assert manifest["dataTimestamp"] == "2026-10-28T10:06:48+00:00"
        assert manifest["rankingRefresh"] == refresh
        program = _read(root / "frontend/public/data/programs.json")[0]
        assert program["materials"] == ["履历", "推荐信"]
        assert program["requirementNotes"] == cycle["requirements"]["notes"]
        assert program["requirements"]["gre"] == "GRE optional"
        assert program["timeline"][0]["date"] == "2026-10-01"
        assert _read(root / "generated/admission_cycles.json")[0]["materials"] == program["materials"]
        assert program["materialSourceUrl"] == program["requirementSourceUrls"]["language"] == source[1]["url"]
        assert program["requirementSourceUrl"] == program["fees"][0]["sourceUrl"] == source[0]["url"]
        assert program["evidenceUrls"] == sorted(row["url"] for row in source)
        assert not program["verified"] and program["deadlineReviewed"]
        assert len(program["timeline"]) == 7
        assert [r["date"] for r in program["deadlines"]] == ["2026-12-31", "2027-01-15"]
        assert program["deadlines"][1]["beforeDate"] is True
        assert "beforeDate" not in program["deadlines"][0]
        assert all(d["applicantGroup"] == "Unknown" for d in program["deadlines"])
        assert [r["date"] for r in program["applicationWindows"]] == ["2026-10-01"]
        assert manifest["quality"]["programsWithMaterials"] == 1


def test_invalid_inputs_do_not_replace_published_data() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _fixture(root)
        run_all(root, strict=True)
        database = root / "normalized/rankingselect.sqlite"
        old = database.read_bytes()
        package = root / "raw/universities/u_example"
        projects = _read(package / "projects.json")
        cycle = projects[0]["admission_cycles"][0]
        cycle["materials"] = ["CV"]
        cycle["requirements"]["source_id"] = "not_here"
        cycle["requirements"]["gre"]["source_id"] = "not_here"
        cycle["fees"][0].update(source_id="not_here", amount="-1")
        cycle["timelines"][0].update(date="2027-02-30")
        projects[0]["admission_cycles"].append({**cycle, "cycle_id": "28fall", "academic_year": 2028})
        _write_json(package / "projects.json", projects)
        try:
            run_all(root, strict=True)
        except PipelineError:
            pass
        else:
            raise AssertionError("严格构建未拒绝错误数据")
        assert database.read_bytes() == old
        run_all(root)
        issues = _read(root / "generated/validation_issues.json")
        assert {r["entity_type"] for r in issues if r["code"] == "missing_source_reference"} == {
            "requirements", "requirements.gre", "materials", "fee",
        }
        assert {"invalid_fee", "invalid_timeline_date", "multiple_current_cycles"} <= {r["code"] for r in issues}
        assert not _read(root / "generated/programs.json")


def test_manual_review_and_cycle_switch() -> None:
    """审核只改变明确选中的事实；切换后旧周期的要求、费用与证据均可追溯。"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _fixture(root)
        package = root / "raw/universities/u_example"
        projects = _read(package / "projects.json")
        project = projects[0]
        sources = _read(package / "sources.json")
        sources.append({**sources[0], "source_id": "src_admissions", "url": "https://example.edu/admissions"})
        _write_json(package / "sources.json", sources)
        current = project["admission_cycles"][0]
        current["timelines"][0]["verification_status"] = "needs_review"
        future = deepcopy(current)
        future.update(cycle_id="28fall", academic_year=2028, status="historical", timelines=[], fees=[], requirements={})
        project["admission_cycles"].append(future)
        _write_json(package / "projects.json", projects)

        def invoke(command, cycle, *extra):
            output = io.StringIO()
            with redirect_stdout(output), redirect_stderr(io.StringIO()):
                review_main(["--root", str(root), command, "--university", "u_example",
                             "--project", project["project_id"], "--cycle", cycle, *extra])
            return json.loads(output.getvalue())

        row = invoke("list", "27fall", "--kind", "timeline")
        flags = ["--kind", "timeline", "--record", row["record"], "--source", "src_admissions",
                 "--reviewer", "测试审核员", "--decision", "官方录取页面已核对日期和申请群组"]
        try:
            invoke("verify", "27fall", *flags, "--apply")
        except SystemExit as exc:
            assert exc.code == 2
        else:
            raise AssertionError("不能静默替换现有来源")
        flags += ["--reject", "src_program"]
        assert not invoke("verify", "27fall", *flags)["applied"]
        assert _read(package / "projects.json") == projects and not _read(package / "reviews.json")
        assert invoke("verify", "27fall", *flags, "--apply")["applied"]
        run_all(root, strict=True)
        assert _read(root / "generated/programs.json")[0]["verified"]
        review = _read(root / "generated/reviews.json")[0]
        assert review["entity_id"].endswith(row["record"])
        assert review["selected_source_id"] == "src_admissions" and review["rejected_source_ids"] == ["src_program"]
        assert _read(root / "generated/programs.json")[0]["timeline"][0]["sourceUrl"] == sources[1]["url"]
        assert invoke("activate", "28fall", "--apply")["applied"]
        run_all(root, strict=True)
        programs = _read(root / "generated/programs.json")
        assert len(programs) == 1 and programs[0]["cycleId"] == "28fall"
        assert not programs[0]["deadlines"] and not programs[0]["fees"] and not programs[0]["verified"]
        assert len(_read(root / "generated/admission_cycles.json")) == 2
        assert _read(root / "generated/timelines.json")[0]["cycle_id"] == "27fall"
        assert _read(root / "generated/fees.json")[0]["amount"] == "25000"


def test_duplicate_evidence_and_history() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _fixture(root)
        package = root / "raw/universities/u_example"
        sources = _read(package / "sources.json")
        sources.append({**sources[0], "source_id": "also", "url": "https://example.edu/second"})
        _write_json(package / "sources.json", sources)
        projects = _read(package / "projects.json")
        cycle = projects[0]["admission_cycles"][0]
        events = cycle["timelines"]
        events[0]["timeline_id"] = "application_deadline"
        events.append({**events[0], "source_id": "also"})
        _write_json(package / "projects.json", projects)
        result = run_all(root, strict=True)
        program = _read(root / "generated/programs.json")[0]
        assert result["counts"]["timelines"] == 2 and len(program["deadlines"]) == 1
        assert {t["sourceUrl"] for t in program["timeline"]} == {s["url"] for s in sources}
        events[1]["date"] = "2027-01-16"
        _write_json(package / "projects.json", projects)
        run_all(root)
        assert any(r["code"] == "duplicate_timeline_id" for r in _read(root / "generated/validation_issues.json"))
        events.pop()
        cycle["status"] = "historical"
        _write_json(package / "projects.json", projects)
        result = run_all(root, strict=True)
        assert result["counts"]["projects"] == 1 and result["quality"]["currentPrograms"] == 0
        assert not _read(root / "generated/programs.json")


def test_program_scope() -> None:
    """信息页即使携带真实截止日期也不参加提醒；留存原始项目和历史证据。"""
    noise = [
        "Bachelor Of Accounting Finance Hons (catalog listing)", "Phd Computer Science (catalog listing)",
        "VPN with MFA (test operation)", "For students: Instructions for setting up MFA",
        "MFA general information", "Ccna", "Sitemap", "How To Apply", "Graduate Diploma Nursing",
        "Eligibility", "Researchers teaching on the Master's Programme in Business Development",
        "Bachelor And Single Cycle Master Degree", "Autres Formations Internationales",
    ]
    keep = ["MFA Fine Arts", "MFA", "Creative Writing MFA", "MBA", "MSN", "MPH", "MSc Privacy Engineering",
            "BSc / MSc Data Science", "Doctor of Philosophy & Master of Philosophy", "M.S./Ph.D. in Robotics",
            "Computer Science (catalog listing)", "Data Protection", "JD/MBA", "BPhil Philosophy"]
    for title in keep:
        assert not exclusion_reason(title, "https://example.edu/admissions/"), title
    assert exclusion_reason("Data Protection", "https://example.edu/statutory-legal-policies/data-protection")
    assert exclusion_reason("Example MSc Chemistry", "https://example.edu/faculty/profile/example")
    assert not exclusion_reason("MSc Chemistry", "https://example.edu/faculty/chemistry")
    assert exclusion_reason("Apprentissage", "https://example.fr/formation/alternance/apprentissage")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _fixture(root)
        path = root / "raw/universities/u_example/projects.json"
        original = _read(path)[0]
        projects = []
        for index, title in enumerate(noise + keep):
            row = deepcopy(original)
            row.update(project_id=f"u_example_main_{index}", name=title, verification_status="needs_review")
            projects.append(row)
        _write_json(path, projects)
        report = run_all(root, strict=True)
        assert report["counts"]["projects"] == len(noise + keep)
        assert report["counts"]["timelines"] == len(noise + keep)
        assert report["quality"]["programsWithDeadline"] == len(keep)
        assert report["quality"]["excludedPrograms"] == len(noise)
        published = _read(root / "frontend/public/data/programs.json")
        assert {p["program"] for p in published} == set(keep)
        assert _read(root / "generated/program_coverage.json")[0]["programCount"] == len(keep)
        args = SimpleNamespace(university="u_example", project=None, cycle=None, kind="project", include_gaps=True)
        assert {r["project"] for r in pending(root, args)} == {p["id"] for p in published}


def test_admission_guides() -> None:
    """校级说明不替代专业要求；切换周期、撤销来源后不再公开。"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _fixture(root)
        package = root / "raw/universities/u_example"
        guides = [
            dict(source_id=f"src_guide_{i}", source_type="official_web", url="https://example.edu/admissions",
                 retrieved_at="2026-12-23T00:00:00Z", verification_status=status,
                 evidence_text="Applicants must submit transcripts.", content_hash="sample",
                 admission_guide={"cycle_id": cycle, "summary": "申请时须提交成绩单。"})
            for i, (cycle, status) in enumerate([("27fall", "needs_review"), ("28fall", "extracted"),
                                                ("27fall", "rejected")])
        ]
        path = package / "sources.json"
        _write_json(path, _read(path) + guides)
        report = run_all(root, strict=True)
        assert report["quality"]["universitiesWithGuides"] == 1
        uni = _read(root / "generated/universities.json")["u_example"]
        assert len(uni["admissionGuides"]) == 1
        assert uni["admissionGuides"][0]["verificationStatus"] == "needs_review"
        p, = _read(root / "generated/programs.json")
        assert p["materials"] == [] and p["requirements"]["academic"] == "2:1 degree"
        sources = _read(path)
        sources[1]["admission_guide"]["summary"] = " "
        _write_json(path, sources)
        try:
            run_all(root, strict=True)
        except PipelineError:
            pass
        else:
            raise AssertionError("不应发布空白指南")


def main() -> None:
    test_admission_guides()
    test_build_and_export()
    test_rebuild_is_deterministic()
    test_evidence_and_precision()
    test_invalid_inputs_do_not_replace_published_data()
    test_manual_review_and_cycle_switch()
    test_duplicate_evidence_and_history()
    test_program_scope()
    print("[data-pipeline-test] passed")


if __name__ == "__main__":
    main()
