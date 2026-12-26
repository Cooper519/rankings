"""Build RankingSelect's canonical SQLite database and static JSON exports.

The pipeline has one direction only::

    raw university/ranking inputs -> normalized/rankingselect.sqlite
        -> generated JSON -> frontend/public/data JSON

It intentionally does not read ``frontend/public/data/programs.json``.  That
file used to be both an input and an output, which made stale legacy records
impossible to distinguish from data built from the versioned raw packages.

The implementation uses only the Python standard library so it can run in CI
without installing the scraper's optional dependencies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, MutableMapping, Optional, Sequence, Tuple
from urllib.parse import urlparse

if __package__:
    from . import txt_to_package as contract
    from .program_scope import CONFLICTING_HOMEPAGES, exclusion_reason
else:
    import txt_to_package as contract
    from program_scope import CONFLICTING_HOMEPAGES, exclusion_reason


ROOT = Path(__file__).resolve().parent.parent
SCHEMA_VERSION = 3
RANKING_SOURCES = ("qs", "the", "arwu", "usnews", "csrankings")
ID_RE = re.compile(r"^[a-z0-9]+(?:[_-][a-z0-9]+)*$")
REQUIREMENT_FIELDS = ("language", "gre", "gmat", "academic")


COUNTRY_ALIASES = {
    "us": "United States",
    "usa": "United States",
    "uk": "United Kingdom",
    "britain": "United Kingdom",
    "uae": "United Arab Emirates",
    "russian federation": "Russia",
    "south korea": "Korea, South",
    "republic of korea": "Korea, South",
    "hong kong sar": "Hong Kong",
    "macao": "Macau",
    "china-taiwan": "Taiwan",
    "brunei": "Brunei Darussalam",
    "czech republic": "Czechia",
    "northern cyprus": "Cyprus",
    "turkiye": "Turkey",
}

COUNTRY_TO_REGION: Dict[str, str] = {}


def _fill_region(countries: Sequence[str], region: str) -> None:
    for country in countries:
        COUNTRY_TO_REGION[country] = region


_fill_region(
    ["France", "Germany", "Netherlands", "Belgium", "Austria", "Switzerland", "Luxembourg"],
    "Western Europe",
)
_fill_region(
    ["Sweden", "Norway", "Denmark", "Finland", "Iceland", "Ireland", "Estonia", "Latvia", "Lithuania"],
    "Northern Europe",
)
_fill_region(
    ["Italy", "Spain", "Portugal", "Greece", "Cyprus", "Malta", "Slovenia", "Croatia", "Serbia"],
    "Southern Europe",
)
_fill_region(
    ["Poland", "Czechia", "Hungary", "Romania", "Bulgaria", "Slovakia", "Ukraine", "Russia"],
    "Eastern Europe",
)
_fill_region(["United States", "Canada"], "North America")
_fill_region(["Mexico", "Brazil", "Argentina", "Chile", "Colombia", "Peru", "Costa Rica"], "Latin America")
_fill_region(["United Kingdom"], "United Kingdom")
_fill_region(["Australia", "New Zealand"], "Oceania")
_fill_region(["China", "Hong Kong", "Macau", "Taiwan"], "China")
_fill_region(
    [
        "Turkey", "Israel", "Saudi Arabia", "United Arab Emirates", "Qatar", "Jordan",
        "Lebanon", "Oman", "Bahrain", "Egypt", "Iran", "Iraq", "Kuwait", "Morocco",
    ],
    "Middle East",
)
_fill_region(
    [
        "Japan", "Korea, South", "Singapore", "India", "Malaysia", "Thailand", "Indonesia",
        "Pakistan", "Vietnam", "Philippines", "Kazakhstan", "Uzbekistan", "Brunei Darussalam",
        "Bangladesh", "Sri Lanka",
    ],
    "Asia",
)
_fill_region(["South Africa", "Ghana", "Nigeria", "Kenya"], "Africa")


SCHEMA_SQL = """
CREATE TABLE schema_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE universities (
    university_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '',
    website TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    package_status TEXT NOT NULL DEFAULT 'ranking_only',
    source_path TEXT NOT NULL DEFAULT ''
);

CREATE TABLE university_aliases (
    alias_id TEXT PRIMARY KEY,
    canonical_id TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (alias_id) REFERENCES universities(university_id),
    FOREIGN KEY (canonical_id) REFERENCES universities(university_id)
);

CREATE TABLE data_packages (
    university_id TEXT PRIMARY KEY,
    package_path TEXT NOT NULL,
    package_version TEXT NOT NULL DEFAULT '',
    manifest_status TEXT NOT NULL,
    projects_status TEXT NOT NULL,
    sources_status TEXT NOT NULL,
    project_count INTEGER NOT NULL DEFAULT 0,
    source_count INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (university_id) REFERENCES universities(university_id)
);

CREATE TABLE campuses (
    university_id TEXT NOT NULL,
    campus_id TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (university_id, campus_id),
    FOREIGN KEY (university_id) REFERENCES universities(university_id)
);

CREATE TABLE sources (
    university_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL DEFAULT '',
    retrieved_at TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    evidence_text TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (university_id, source_id),
    FOREIGN KEY (university_id) REFERENCES universities(university_id)
);

CREATE TABLE admission_guides (
    university_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    cycle_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    PRIMARY KEY (university_id, source_id, cycle_id),
    FOREIGN KEY (university_id, source_id) REFERENCES sources(university_id, source_id)
);

CREATE TABLE projects (
    project_id TEXT PRIMARY KEY,
    university_id TEXT NOT NULL,
    campus_id TEXT NOT NULL,
    normalized_program_code TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    degree TEXT,
    subject TEXT,
    department TEXT,
    study_mode TEXT,
    teaching_language_json TEXT NOT NULL DEFAULT '[]',
    official_url TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    verification_status TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (university_id, campus_id) REFERENCES campuses(university_id, campus_id)
);

CREATE TABLE admission_cycles (
    project_id TEXT NOT NULL,
    cycle_id TEXT NOT NULL,
    academic_year INTEGER,
    entry_term TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT '',
    source_id TEXT,
    materials_json TEXT NOT NULL DEFAULT '[]',
    material_source_id TEXT,
    material_verification_status TEXT NOT NULL DEFAULT 'needs_review',
    PRIMARY KEY (project_id, cycle_id),
    FOREIGN KEY (project_id) REFERENCES projects(project_id)
);

CREATE TABLE timelines (
    project_id TEXT NOT NULL,
    cycle_id TEXT NOT NULL,
    timeline_id TEXT NOT NULL,
    event TEXT NOT NULL DEFAULT '',
    date_type TEXT NOT NULL DEFAULT 'unknown',
    date TEXT,
    date_end TEXT,
    before_date INTEGER NOT NULL DEFAULT 0,
    applicant_group TEXT NOT NULL DEFAULT 'all',
    round TEXT,
    source_id TEXT,
    verification_status TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (project_id, cycle_id, timeline_id),
    FOREIGN KEY (project_id, cycle_id) REFERENCES admission_cycles(project_id, cycle_id)
);

CREATE TABLE requirements (
    project_id TEXT NOT NULL,
    cycle_id TEXT NOT NULL,
    language_status TEXT NOT NULL DEFAULT 'unknown',
    language_tests_json TEXT NOT NULL DEFAULT '[]',
    gre_status TEXT NOT NULL DEFAULT 'unknown',
    gre_min_score TEXT,
    gmat_status TEXT NOT NULL DEFAULT 'unknown',
    gmat_min_score TEXT,
    academic_status TEXT NOT NULL DEFAULT 'unknown',
    academic_description TEXT,
    notes TEXT NOT NULL DEFAULT '',
    source_id TEXT,
    verification_status TEXT NOT NULL DEFAULT '',
    raw_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (project_id, cycle_id),
    FOREIGN KEY (project_id, cycle_id) REFERENCES admission_cycles(project_id, cycle_id)
);

CREATE TABLE fees (
    project_id TEXT NOT NULL,
    cycle_id TEXT NOT NULL,
    fee_id TEXT NOT NULL,
    fee_type TEXT NOT NULL DEFAULT '',
    amount TEXT,
    currency TEXT,
    period TEXT,
    applicant_group TEXT NOT NULL DEFAULT 'all',
    condition TEXT NOT NULL DEFAULT '',
    source_id TEXT,
    verification_status TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (project_id, cycle_id, fee_id),
    FOREIGN KEY (project_id, cycle_id) REFERENCES admission_cycles(project_id, cycle_id)
);

CREATE TABLE reviews (
    university_id TEXT NOT NULL,
    review_id TEXT NOT NULL,
    entity_type TEXT NOT NULL DEFAULT '',
    entity_id TEXT NOT NULL DEFAULT '',
    field_name TEXT NOT NULL DEFAULT '',
    selected_source_id TEXT,
    rejected_source_ids_json TEXT NOT NULL DEFAULT '[]',
    decision TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (university_id, review_id),
    FOREIGN KEY (university_id) REFERENCES universities(university_id)
);

CREATE TABLE ranking_entries (
    source TEXT NOT NULL,
    row_index INTEGER NOT NULL,
    edition INTEGER,
    rank INTEGER NOT NULL,
    university_id TEXT NOT NULL,
    name TEXT NOT NULL,
    country TEXT NOT NULL DEFAULT '',
    score REAL,
    source_path TEXT NOT NULL,
    PRIMARY KEY (source, row_index),
    FOREIGN KEY (university_id) REFERENCES universities(university_id)
);

CREATE TABLE validation_issues (
    issue_id INTEGER PRIMARY KEY,
    severity TEXT NOT NULL,
    code TEXT NOT NULL,
    package_id TEXT NOT NULL DEFAULT '',
    entity_type TEXT NOT NULL DEFAULT '',
    entity_id TEXT NOT NULL DEFAULT '',
    source_path TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL
);

CREATE INDEX idx_projects_university ON projects(university_id);
CREATE INDEX idx_cycles_status ON admission_cycles(status);
CREATE INDEX idx_timelines_date_type ON timelines(date_type);
CREATE INDEX idx_rankings_university ON ranking_entries(university_id);
CREATE INDEX idx_issues_code ON validation_issues(code);
"""


class PipelineError(RuntimeError):
    """Raised when an output cannot be built safely."""


class IssueCollector:
    def __init__(self) -> None:
        self.items: List[Dict[str, str]] = []

    def add(
        self,
        severity: str,
        code: str,
        message: str,
        package_id: str = "",
        entity_type: str = "",
        entity_id: str = "",
        source_path: str = "",
    ) -> None:
        self.items.append(
            {
                "severity": severity,
                "code": code,
                "packageId": package_id,
                "entityType": entity_type,
                "entityId": entity_id,
                "sourcePath": source_path,
                "message": message,
            }
        )

    def counts(self) -> Dict[str, int]:
        return dict(sorted(Counter(item["severity"] for item in self.items).items()))


def normalize_country(value: Any) -> str:
    text = str(value or "").strip()
    return COUNTRY_ALIASES.get(text.lower(), text) if text else ""


def region_for(country: str) -> str:
    return COUNTRY_TO_REGION.get(country, "Other")


def normalize_name(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    text = re.sub(r"\s*\(.*?\)\s*", " ", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _read_json(path: Path, issues: IssueCollector, package_id: str, label: str, default: Any) -> Any:
    if not path.is_file():
        issues.add(
            "warning",
            "%s_missing" % label,
            "%s is missing" % path.name,
            package_id=package_id,
            source_path=str(path),
        )
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        issues.add(
            "error",
            "%s_unreadable" % label,
            "%s cannot be parsed: %s" % (path.name, exc),
            package_id=package_id,
            source_path=str(path),
        )
        return default


def _valid_id(value: Any) -> bool:
    return bool(value and ID_RE.match(str(value)))


def _parse_timestamp(value: Any) -> Optional[datetime]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if re.fullmatch(r"\d{8}T\d{6}Z", text):
            parsed = datetime.strptime(text, "%Y%m%dT%H%M%SZ")
        else:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = datetime.combine(date.fromisoformat(text[:10]), datetime.min.time())
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _stable_timestamp(values: Iterable[Any]) -> str:
    parsed = [stamp for stamp in (_parse_timestamp(value) for value in values) if stamp is not None]
    if not parsed:
        return ""
    return max(parsed).isoformat(timespec="seconds")


def _source_files(root: Path) -> List[Path]:
    files: List[Path] = []
    raw_universities = root / "raw" / "universities"
    if raw_universities.is_dir():
        for package in sorted(path for path in raw_universities.iterdir() if path.is_dir()):
            for name in ("manifest.json", "projects.json", "sources.json", "reviews.json"):
                path = package / name
                if path.is_file():
                    files.append(path)
    alias_path = _alias_input_path(root)
    if alias_path.is_file():
        files.append(alias_path)
    for source in RANKING_SOURCES:
        path = _ranking_input_path(root, source)
        if path.is_file():
            files.append(path)
        manifest = root / "raw" / "rankings" / source / "manifest.json"
        if manifest.is_file():
            files.append(manifest)
    return sorted(set(files), key=lambda path: path.relative_to(root).as_posix())


def _corpus_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in _source_files(root):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _ranking_input_path(root: Path, source: str) -> Path:
    canonical = root / "raw" / "rankings" / source / "normalized.json"
    if canonical.is_file():
        return canonical
    return root / "frontend" / "public" / "data" / "rankings" / (source + ".json")


def _alias_input_path(root: Path) -> Path:
    canonical = root / "raw" / "university_aliases.json"
    if canonical.is_file():
        return canonical
    return root / "frontend" / "public" / "data" / "university_aliases.json"


def _upsert_university(
    conn: sqlite3.Connection,
    university_id: str,
    name: str,
    country: str = "",
    region: str = "",
    website: str = "",
    updated_at: str = "",
    package_status: str = "ranking_only",
    source_path: str = "",
) -> None:
    country = normalize_country(country)
    region = region or region_for(country)
    existing = conn.execute(
        "SELECT * FROM universities WHERE university_id = ?", (university_id,)
    ).fetchone()
    if existing is None:
        conn.execute(
            """INSERT INTO universities
               (university_id, name, country, region, website, updated_at, package_status, source_path)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                university_id,
                name or university_id,
                country,
                region,
                website or "",
                updated_at or "",
                package_status,
                source_path,
            ),
        )
        return
    conn.execute(
        """UPDATE universities SET
               name = CASE WHEN ? <> '' THEN ? ELSE name END,
               country = CASE WHEN ? <> '' THEN ? ELSE country END,
               region = CASE WHEN ? <> '' AND ? <> 'Other' THEN ? ELSE region END,
               website = CASE WHEN ? <> '' THEN ? ELSE website END,
               updated_at = CASE WHEN ? <> '' THEN ? ELSE updated_at END,
               package_status = CASE WHEN ? = 'package' THEN 'package' ELSE package_status END,
               source_path = CASE WHEN ? <> '' THEN ? ELSE source_path END
           WHERE university_id = ?""",
        (
            name or "", name or "", country, country, region, region, region,
            website or "", website or "", updated_at or "", updated_at or "",
            package_status, source_path, source_path, university_id,
        ),
    )


def _generated_id(prefix: str, *parts: Any) -> str:
    body = "|".join(str(part or "") for part in parts).encode("utf-8")
    return "%s_%s" % (prefix, hashlib.sha256(body).hexdigest()[:12])


def _http_url(value: Any) -> bool:
    try:
        return bool(isinstance(value, str) and contract._validate_url(value, "url"))
    except ValueError:
        return False


def _insert_package(
    conn: sqlite3.Connection,
    package_dir: Path,
    issues: IssueCollector,
    timestamps: List[Any],
    seen_project_ids: MutableMapping[str, str],
) -> None:
    directory_id = package_dir.name
    manifest_path = package_dir / "manifest.json"
    manifest = _read_json(manifest_path, issues, directory_id, "manifest", {})
    if not isinstance(manifest, dict):
        issues.add("error", "manifest_not_object", "manifest.json must be an object", directory_id)
        manifest = {}

    manifest_id = str(manifest.get("university_id") or directory_id)
    university_id = directory_id
    if manifest_id != directory_id:
        issues.add(
            "error",
            "manifest_directory_mismatch",
            "manifest university_id %r differs from package directory %r" % (manifest_id, directory_id),
            directory_id,
            "university",
            manifest_id,
            str(manifest_path),
        )
    if not _valid_id(university_id):
        issues.add(
            "warning",
            "noncanonical_university_id",
            "university id does not match the ASCII contract",
            directory_id,
            "university",
            university_id,
            str(manifest_path),
        )
    updated_at = str(manifest.get("updated_at") or "")
    if updated_at:
        timestamps.append(updated_at)
    _upsert_university(
        conn,
        university_id,
        str(manifest.get("name") or university_id),
        str(manifest.get("country") or ""),
        str(manifest.get("region") or ""),
        str(manifest.get("website") or ""),
        updated_at,
        "package",
        str(package_dir.relative_to(package_dir.parents[2])).replace("\\", "/"),
    )

    sources_path = package_dir / "sources.json"
    sources = _read_json(sources_path, issues, university_id, "sources", [])
    sources_status = "ok" if sources_path.is_file() and isinstance(sources, list) else "invalid"
    if not isinstance(sources, list):
        issues.add("error", "sources_not_array", "sources.json must be an array", university_id)
        sources = []
    source_ids: set = set()
    review_targets = defaultdict(set)

    def check_reference(source_id: Any, kind: str, target: str, required: bool = True) -> None:
        """来源 ID 只在同一院校包内有效，不能依据另一个包的同名来源通过。"""
        if source_id is None and not required:
            return
        if not isinstance(source_id, str) or source_id not in source_ids:
            issues.add("error", "missing_source_reference", f"{kind} 缺少有效来源：{source_id!r}",
                       university_id, kind, target)

    def check_status(row: Mapping[str, Any], kind: str, target: str, key: str = "verification_status") -> None:
        if key in row and str(row[key]) not in contract.VERIFICATION_STATUSES:
            issues.add("error", "invalid_verification_status", f"无效的 {key}：{row[key]!r}",
                       university_id, kind, target)

    source_count = 0
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            issues.add("error", "source_not_object", "source entry %d is not an object" % index, university_id)
            continue
        source_id = str(source.get("source_id") or _generated_id("src", university_id, index, source.get("url")))
        if source_id in source_ids:
            issues.add(
                "error", "duplicate_source_id", "duplicate source_id in package",
                university_id, "source", source_id, str(sources_path),
            )
            continue
        source_ids.add(source_id)
        if not _http_url(source.get("url")):
            issues.add("error", "invalid_source_url", "来源 URL 必须为 HTTP(S)",
                       university_id, "source", source_id, str(sources_path))
        # 历史采集器额外记录了网络访问状态；不能将它们升级为人工核验。
        if source.get("verification_status") not in ("blocked", "pending"):
            check_status(source, "source", source_id)
        retrieved_at = str(source.get("retrieved_at") or "")
        if retrieved_at:
            timestamps.append(retrieved_at)
        conn.execute(
            """INSERT INTO sources
               (university_id, source_id, url, source_type, retrieved_at, verification_status,
                title, content_hash, evidence_text)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                university_id,
                source_id,
                str(source.get("url") or ""),
                str(source.get("source_type") or ""),
                retrieved_at,
                str(source.get("verification_status") or ""),
                str(source.get("title") or ""),
                str(source.get("content_hash") or ""),
                str(source.get("evidence_text") or ""),
            ),
        )
        # 校级申请说明只归属院校与周期，不下发为每个专业的硬性门槛。
        if "admission_guide" in source:
            guide = source["admission_guide"]
            if (not isinstance(guide, dict) or not _valid_id(guide.get("cycle_id"))
                    or not isinstance(guide.get("summary"), str) or not guide["summary"].strip()
                    or not str(source.get("url") or "").startswith("https://")
                    or source.get("source_type") not in {"official_web", "official_pdf", "official_api"}
                    or not source.get("evidence_text") or not source.get("content_hash")):
                issues.add("error", "invalid_admission_guide", "校级说明缺少周期、摘要或官方证据",
                           university_id, "source", source_id)
            else:
                conn.execute("INSERT INTO admission_guides VALUES (?, ?, ?, ?)",
                             (university_id, source_id, guide["cycle_id"], guide["summary"].strip()))
        source_count += 1

    projects_path = package_dir / "projects.json"
    projects = _read_json(projects_path, issues, university_id, "projects", [])
    projects_status = "ok" if projects_path.is_file() and isinstance(projects, list) else "missing_or_invalid"
    if not isinstance(projects, list):
        issues.add("error", "projects_not_array", "projects.json must be an array", university_id)
        projects = []
    if projects_path.is_file() and not projects:
        projects_status = "empty"
        issues.add(
            "warning",
            "projects_empty",
            "projects.json contains no project records",
            package_id=university_id,
            source_path=str(projects_path),
        )

    imported_projects = 0
    for project_index, project in enumerate(projects):
        if not isinstance(project, dict):
            issues.add("error", "project_not_object", "project entry is not an object", university_id)
            continue
        project_id = str(project.get("project_id") or "")
        project_name = str(project.get("name") or "").strip()
        if not project_id or not project_name:
            issues.add(
                "error", "project_missing_identity", "project requires project_id and name",
                university_id, "project", project_id, str(projects_path),
            )
            continue
        if project_id in seen_project_ids:
            issues.add(
                "error",
                "duplicate_project_id",
                "project id already appeared in package %s; duplicate quarantined" % seen_project_ids[project_id],
                university_id,
                "project",
                project_id,
                str(projects_path),
            )
            continue
        seen_project_ids[project_id] = university_id
        review_targets["project"].add(project_id)
        check_status(project, "project", project_id)
        if not _http_url(project.get("official_url")):
            issues.add("error", "invalid_project_url", "项目必须保留官方 HTTP(S) 入口",
                       university_id, "project", project_id, str(projects_path))
        project_university_id = str(project.get("university_id") or university_id)
        if project_university_id != university_id:
            issues.add(
                "error", "project_university_mismatch",
                "project university_id %r differs from package %r" % (project_university_id, university_id),
                university_id, "project", project_id, str(projects_path),
            )
            project_university_id = university_id
        campus_id = str(project.get("campus_id") or "main")
        conn.execute(
            "INSERT OR IGNORE INTO campuses (university_id, campus_id, name) VALUES (?, ?, ?)",
            (university_id, campus_id, campus_id.replace("_", " ").title()),
        )
        conn.execute(
            """INSERT INTO projects
               (project_id, university_id, campus_id, normalized_program_code, name, degree,
                subject, department, study_mode, teaching_language_json, official_url, status,
                verification_status, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                project_id,
                project_university_id,
                campus_id,
                str(project.get("normalized_program_code") or ""),
                project_name,
                project.get("degree"),
                project.get("subject"),
                project.get("department"),
                project.get("study_mode"),
                _json_text(project.get("teaching_language") or []),
                str(project.get("official_url") or ""),
                str(project.get("status") or "active"),
                str(project.get("verification_status") or ""),
                str(project.get("notes") or ""),
            ),
        )
        imported_projects += 1

        cycles = project.get("admission_cycles") or []
        if not isinstance(cycles, list):
            issues.add(
                "error", "cycles_not_array", "admission_cycles must be an array",
                university_id, "project", project_id, str(projects_path),
            )
            cycles = []
        seen_cycles: set = set()
        current_count = sum(isinstance(c, dict) and c.get("status") == "current" for c in cycles)
        if current_count > 1:
            issues.add("error", "multiple_current_cycles", "同一项目最多允许一个当前申请周期",
                       university_id, "project", project_id, str(projects_path))
        if current_count == 1 and project.get("status", "active") == "active":
            reason = exclusion_reason(project_name, str(project.get("official_url") or ""))
            if reason:
                issues.add("warning", reason, f"非硕士项目或信息页，仅保留原始记录：{project_name}",
                           university_id, "project", project_id, str(projects_path))
        for cycle_index, cycle in enumerate(cycles):
            if not isinstance(cycle, dict):
                issues.add("error", "cycle_not_object", "cycle is not an object", university_id, "project", project_id)
                continue
            cycle_id = str(cycle.get("cycle_id") or _generated_id("cycle", project_id, cycle_index))
            if cycle_id in seen_cycles:
                issues.add(
                    "error", "duplicate_cycle_id", "duplicate cycle_id within project",
                    university_id, "cycle", "%s:%s" % (project_id, cycle_id), str(projects_path),
                )
                continue
            seen_cycles.add(cycle_id)
            cycle_key = f"{project_id}/{cycle_id}"
            review_targets["cycle"].add(cycle_key)
            check_status(cycle, "cycle", cycle_key)
            check_reference(cycle.get("source_id"), "cycle", cycle_key, required=False)
            academic_year = cycle.get("academic_year")
            term = str(cycle.get("entry_term") or "")
            if (not isinstance(academic_year, int) or not 2000 <= academic_year <= 2200
                    or term not in contract.ENTRY_TERMS or cycle_id != f"{academic_year % 100:02d}{term}"
                    or str(cycle.get("status")) not in contract.CYCLE_STATUSES):
                issues.add("error", "invalid_cycle", "周期、入学学年、学期或状态不一致",
                           university_id, "cycle", cycle_key, str(projects_path))
            if not isinstance(academic_year, int):
                academic_year = None
            materials = cycle.get("materials", [])
            if (not isinstance(materials, list)
                    or any(not isinstance(item, str) or not item.strip() for item in materials)
                    or len(set(materials)) != len(materials)):
                issues.add("error", "invalid_materials", "材料必须为无重复项的非空字符串列表",
                           university_id, "materials", cycle_key, str(projects_path))
                materials = []
            if materials:
                review_targets["materials"].add(cycle_key)
            check_reference(cycle.get("material_source_id"), "materials", cycle_key, required=bool(materials))
            check_status(cycle, "materials", cycle_key, "material_verification_status")
            conn.execute(
                """INSERT INTO admission_cycles
                   (project_id, cycle_id, academic_year, entry_term, status, verification_status, source_id,
                    materials_json, material_source_id, material_verification_status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    project_id,
                    cycle_id,
                    academic_year,
                    str(cycle.get("entry_term") or ""),
                    str(cycle.get("status") or ""),
                    str(cycle.get("verification_status") or ""),
                    cycle.get("source_id"),
                    _json_text(materials),
                    cycle.get("material_source_id"),
                    str(cycle.get("material_verification_status") or "needs_review"),
                ),
            )

            timelines = cycle.get("timelines") or []
            if not isinstance(timelines, list):
                issues.add("error", "timelines_not_array", "timelines must be an array", university_id, "cycle", cycle_id)
                timelines = []
            seen_timelines = {}
            seen_evidence = set()
            for timeline_index, timeline in enumerate(timelines):
                if not isinstance(timeline, dict):
                    issues.add("error", "timeline_not_object", "timeline is not an object", university_id, "cycle", cycle_id)
                    continue
                timeline_id = str(
                    timeline.get("timeline_id")
                    or _generated_id("timeline", project_id, cycle_id, timeline_index, timeline.get("event"))
                )
                # 旧爬虫把同一事件的多条证据写成了相同 ID。仅来源不同时保留每条证据；
                # 同 ID 但日期、轮次、群组或核验结论不同，必须由维护者解决。
                fact = {k: v for k, v in timeline.items() if k != "source_id"}
                source_key = (timeline_id, str(timeline.get("source_id")))
                if timeline_id in seen_timelines:
                    if seen_timelines[timeline_id] != fact or source_key in seen_evidence:
                        issues.add("error", "duplicate_timeline_id", "同一周期存在重复或冲突的时间事件 ID",
                                   university_id, "timeline", f"{cycle_key}/{timeline_id}")
                        continue
                    issues.add("warning", "timeline_multiple_sources", "保留同一时间事件下不同来源的证据",
                               university_id, "timeline", f"{cycle_key}/{timeline_id}")
                    timeline_id = _generated_id("timeline", project_id, cycle_id, timeline_index, timeline_id)
                seen_timelines[timeline_id] = fact
                seen_evidence.add(source_key)
                timeline_key = f"{cycle_key}/{timeline_id}"
                review_targets["timeline"].add(timeline_key)
                check_status(timeline, "timeline", timeline_key)
                date_type = str(timeline.get("date_type") or "unknown")
                start_date = timeline.get("date")
                end_date = timeline.get("date_end")
                before_date = timeline.get("before_date", False)
                source_id = timeline.get("source_id")
                check_reference(source_id, "timeline", timeline_key)
                try:
                    contract.validate_timeline(date_type, start_date, end_date, before_date)
                except contract.PackageError as exc:
                    issues.add("error", "invalid_timeline_date", str(exc),
                               university_id, "timeline", timeline_key, str(projects_path))
                    continue
                conn.execute(
                    """INSERT INTO timelines
                       (project_id, cycle_id, timeline_id, event, date_type, date, date_end,
                        before_date, applicant_group, round, source_id, verification_status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        project_id,
                        cycle_id,
                        timeline_id,
                        str(timeline.get("event") or ""),
                        date_type,
                        start_date,
                        end_date,
                        int(before_date),
                        str(timeline.get("applicant_group") or "unknown"),
                        timeline.get("round"),
                        source_id,
                        str(timeline.get("verification_status") or ""),
                    ),
                )

            requirements = cycle.get("requirements") or {}
            if not isinstance(requirements, dict):
                issues.add("error", "requirements_not_object", "requirements must be an object", university_id, "cycle", cycle_id)
                requirements = {}
            if requirements:
                review_targets["requirements"].add(cycle_key)
            check_status(requirements, "requirements", cycle_key)
            language = requirements.get("language") or {}
            gre = requirements.get("gre") or {}
            gmat = requirements.get("gmat") or {}
            academic = requirements.get("academic") or {}
            for block_name, block in (("language", language), ("gre", gre), ("gmat", gmat), ("academic", academic)):
                if not isinstance(block, dict):
                    issues.add(
                        "error", "requirement_block_not_object", "%s requirement must be an object" % block_name,
                        university_id, "cycle", cycle_id, str(projects_path),
                    )
                    continue
                check_reference(block.get("source_id"), f"requirements.{block_name}", cycle_key, required=False)
                check_status(block, f"requirements.{block_name}", cycle_key)
                if str(block.get("status", "unknown")) not in contract.REQUIREMENT_STATUSES:
                    issues.add("error", "invalid_requirement_status", f"无效的 {block_name} 要求状态",
                               university_id, "requirements", cycle_key)
            language = language if isinstance(language, dict) else {}
            gre = gre if isinstance(gre, dict) else {}
            gmat = gmat if isinstance(gmat, dict) else {}
            academic = academic if isinstance(academic, dict) else {}
            req_source = requirements.get("source_id")
            check_reference(req_source, "requirements", cycle_key,
                            required=requirements.get("verification_status") == "verified")
            conn.execute(
                """INSERT INTO requirements
                   (project_id, cycle_id, language_status, language_tests_json, gre_status,
                    gre_min_score, gmat_status, gmat_min_score, academic_status,
                    academic_description, notes, source_id, verification_status, raw_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    project_id,
                    cycle_id,
                    str(language.get("status") or "unknown"),
                    _json_text(language.get("tests") or []),
                    str(gre.get("status") or "unknown"),
                    gre.get("min_score"),
                    str(gmat.get("status") or "unknown"),
                    gmat.get("min_score"),
                    str(academic.get("status") or "unknown"),
                    academic.get("description"),
                    str(requirements.get("notes") or ""),
                    req_source,
                    str(requirements.get("verification_status") or ""),
                    _json_text(requirements),
                ),
            )

            fees = cycle.get("fees") or []
            if not isinstance(fees, list):
                issues.add("error", "fees_not_array", "fees must be an array", university_id, "cycle", cycle_id)
                fees = []
            seen_fees: set = set()
            for fee_index, fee in enumerate(fees):
                if not isinstance(fee, dict):
                    issues.add("error", "fee_not_object", "fee is not an object", university_id, "cycle", cycle_id)
                    continue
                fee_id = str(fee.get("fee_id") or _generated_id("fee", project_id, cycle_id, fee_index))
                if fee_id in seen_fees:
                    issues.add("error", "duplicate_fee_id", "同一周期存在重复的费用 ID",
                               university_id, "fee", f"{cycle_key}/{fee_id}")
                    continue
                seen_fees.add(fee_id)
                fee_key = f"{cycle_key}/{fee_id}"
                review_targets["fee"].add(fee_key)
                check_status(fee, "fee", fee_key)
                check_reference(fee.get("source_id"), "fee", fee_key)
                amount = fee.get("amount")
                fee_type = str(fee.get("type") or fee.get("fee_type") or "")
                if (fee_type not in contract.FEE_TYPES or not isinstance(amount, str)
                        or (amount != "unknown" and not contract.NUMBER_RE.fullmatch(amount))):
                    issues.add("error", "invalid_fee", "费用类型或金额不符合规范",
                               university_id, "fee", fee_key, str(projects_path))
                    continue
                if amount == "unknown":
                    amount = None
                conn.execute(
                    """INSERT INTO fees
                       (project_id, cycle_id, fee_id, fee_type, amount, currency, period,
                        applicant_group, condition, source_id, verification_status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        project_id,
                        cycle_id,
                        fee_id,
                        fee_type,
                        amount,
                        fee.get("currency"),
                        fee.get("period"),
                        str(fee.get("applicant_group") or "unknown"),
                        str(fee.get("condition") or ""),
                        fee.get("source_id"),
                        str(fee.get("verification_status") or ""),
                    ),
                )

    reviews_path = package_dir / "reviews.json"
    reviews = _read_json(reviews_path, issues, university_id, "reviews", [])
    if not isinstance(reviews, list):
        issues.add("error", "reviews_not_array", "reviews.json must be an array", university_id)
        reviews = []
    seen_reviews: set = set()
    for review_index, review in enumerate(reviews):
        if not isinstance(review, dict):
            issues.add("error", "invalid_review", "审核记录必须为对象", university_id)
            continue
        review_id = str(review.get("review_id") or _generated_id("review", university_id, review_index))
        if review_id in seen_reviews:
            issues.add("error", "duplicate_review_id", "重复的审核 ID", university_id, "review", review_id)
            continue
        seen_reviews.add(review_id)
        selected = review.get("selected_source_id")
        rejected = review.get("rejected_source_ids", [])
        check_reference(selected, "review", review_id)
        if (not isinstance(rejected, list) or not all(isinstance(s, str) for s in rejected)
                or len(set(rejected)) != len(rejected) or selected in rejected):
            issues.add("error", "invalid_review_sources", "舍弃来源必须唯一且不能包含所选来源",
                       university_id, "review", review_id)
            continue
        for reference in rejected:
            check_reference(reference, "review", review_id)
        if (str(review.get("entity_id")) not in review_targets.get(str(review.get("entity_type")), set())
                or not all(str(review.get(k) or "").strip() for k in ("field_name", "decision", "reviewed_by"))
                or not _parse_timestamp(review.get("reviewed_at"))):
            issues.add("error", "invalid_review", "审核必须指向已有记录并注明字段、依据、人员和时间",
                       university_id, "review", review_id)
            continue
        timestamps.append(review["reviewed_at"])
        conn.execute(
            """INSERT INTO reviews
               (university_id, review_id, entity_type, entity_id, field_name, selected_source_id,
                rejected_source_ids_json, decision, reviewed_by, reviewed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                university_id,
                review_id,
                str(review.get("entity_type") or ""),
                str(review.get("entity_id") or ""),
                str(review.get("field_name") or ""),
                review.get("selected_source_id"),
                _json_text(review.get("rejected_source_ids") or []),
                str(review.get("decision") or ""),
                str(review.get("reviewed_by") or ""),
                str(review.get("reviewed_at") or ""),
            ),
        )

    manifest_status = "ok" if manifest_path.is_file() and manifest else "missing_or_invalid"
    conn.execute(
        """INSERT INTO data_packages
           (university_id, package_path, package_version, manifest_status, projects_status,
            sources_status, project_count, source_count)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            university_id,
            str(package_dir.relative_to(package_dir.parents[2])).replace("\\", "/"),
            str(manifest.get("package_version") or ""),
            manifest_status,
            projects_status,
            sources_status,
            imported_projects,
            source_count,
        ),
    )


def _insert_rankings(
    conn: sqlite3.Connection,
    root: Path,
    issues: IssueCollector,
    timestamps: List[Any],
) -> None:
    for source in RANKING_SOURCES:
        path = _ranking_input_path(root, source)
        manifest_path = root / "raw" / "rankings" / source / "manifest.json"
        if manifest_path.is_file():
            manifest = _read_json(manifest_path, issues, source, "ranking_manifest", {})
            if isinstance(manifest, dict) and manifest.get("capturedAt"):
                timestamps.append(manifest["capturedAt"])
        if "frontend/public/data" in path.as_posix():
            issues.add(
                "warning", "ranking_legacy_fallback",
                "ranking snapshot still comes from frontend output; migrate it to raw/rankings/%s/normalized.json" % source,
                source_path=str(path),
            )
        rows = _read_json(path, issues, source, "ranking", [])
        if not isinstance(rows, list):
            issues.add("error", "ranking_not_array", "ranking snapshot must be an array", source_path=str(path))
            continue
        for row_index, row in enumerate(rows):
            if not isinstance(row, dict):
                issues.add("error", "ranking_row_not_object", "ranking row is not an object", source_path=str(path))
                continue
            university_id = str(row.get("universityId") or row.get("university_id") or "")
            name = str(row.get("name") or university_id)
            rank = row.get("rank")
            if not university_id or not isinstance(rank, int):
                issues.add(
                    "error", "ranking_row_missing_identity", "ranking row requires integer rank and university id",
                    source, "ranking", str(row_index), str(path),
                )
                continue
            _upsert_university(
                conn,
                university_id,
                name,
                str(row.get("country") or ""),
                package_status="ranking_only",
                source_path=str(path.relative_to(root)).replace("\\", "/"),
            )
            edition = row.get("year")
            score = row.get("score")
            if not isinstance(score, (int, float)):
                score = None
            conn.execute(
                """INSERT INTO ranking_entries
                   (source, row_index, edition, rank, university_id, name, country, score, source_path)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    source,
                    row_index,
                    edition if isinstance(edition, int) else None,
                    rank,
                    university_id,
                    name,
                    normalize_country(row.get("country")),
                    score,
                    str(path.relative_to(root)).replace("\\", "/"),
                ),
            )


def _insert_aliases(conn: sqlite3.Connection, root: Path, issues: IssueCollector) -> int:
    path = _alias_input_path(root)
    if "frontend/public/data" in path.as_posix():
        issues.add(
            "warning", "aliases_legacy_fallback",
            "alias registry still comes from frontend output; migrate it to raw/university_aliases.json",
            source_path=str(path),
        )
    document = _read_json(path, issues, "aliases", "aliases", {})
    if not isinstance(document, dict):
        document = {}
    canonical_by_id = document.get("canonicalById") or {}
    reason_by_id = document.get("reasonById") or {}
    if not isinstance(canonical_by_id, dict):
        issues.add("error", "aliases_not_object", "canonicalById must be an object", source_path=str(path))
        canonical_by_id = {}
    existing_ids = {
        row[0] for row in conn.execute("SELECT university_id FROM universities ORDER BY university_id")
    }
    for university_id in sorted(existing_ids):
        canonical_by_id.setdefault(university_id, university_id)
    for alias_id in sorted(canonical_by_id):
        canonical_id = str(canonical_by_id.get(alias_id) or alias_id)
        alias_id = str(alias_id)
        alias_row = conn.execute("SELECT * FROM universities WHERE university_id = ?", (alias_id,)).fetchone()
        canonical_row = conn.execute("SELECT * FROM universities WHERE university_id = ?", (canonical_id,)).fetchone()
        template = canonical_row or alias_row
        if alias_row is None:
            _upsert_university(
                conn,
                alias_id,
                template["name"] if template else alias_id,
                template["country"] if template else "",
                template["region"] if template else "",
                template["website"] if template else "",
                package_status="alias_only",
            )
        if canonical_row is None:
            template = alias_row or conn.execute(
                "SELECT * FROM universities WHERE university_id = ?", (alias_id,)
            ).fetchone()
            _upsert_university(
                conn,
                canonical_id,
                template["name"] if template else canonical_id,
                template["country"] if template else "",
                template["region"] if template else "",
                template["website"] if template else "",
                package_status="alias_only",
            )
        conn.execute(
            "INSERT INTO university_aliases (alias_id, canonical_id, reason) VALUES (?, ?, ?)",
            (alias_id, canonical_id, str(reason_by_id.get(alias_id) or "")),
        )
    version = document.get("version")
    return version if isinstance(version, int) else 1


def _database_counts(conn: sqlite3.Connection) -> Dict[str, int]:
    tables = (
        "universities", "data_packages", "projects", "admission_cycles", "timelines",
        "requirements", "fees", "sources", "reviews", "ranking_entries", "validation_issues",
    )
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admission_guides'").fetchone():
        tables += ("admission_guides",)
    return {table: conn.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0] for table in tables}


def build_database(root: Path = ROOT, database_path: Optional[Path] = None, *, strict: bool = False) -> Dict[str, Any]:
    root = root.resolve()
    database_path = (database_path or root / "normalized" / "rankingselect.sqlite").resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = database_path.with_name(database_path.name + ".tmp")
    if temp_path.exists():
        temp_path.unlink()

    issues = IssueCollector()
    timestamps: List[Any] = []
    corpus_hash = _corpus_hash(root)
    conn = sqlite3.connect(str(temp_path))
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute("PRAGMA page_size = 4096")
        conn.executescript(SCHEMA_SQL)
        seen_project_ids: Dict[str, str] = {}
        raw_dir = root / "raw" / "universities"
        if not raw_dir.is_dir():
            raise PipelineError("raw/universities does not exist")
        for package_dir in sorted(path for path in raw_dir.iterdir() if path.is_dir()):
            _insert_package(conn, package_dir, issues, timestamps, seen_project_ids)
        _insert_rankings(conn, root, issues, timestamps)
        alias_version = _insert_aliases(conn, root, issues)
        built_at = _stable_timestamp(timestamps)

        for issue_id, issue in enumerate(issues.items, 1):
            issue_source_path = issue["sourcePath"]
            if issue_source_path:
                try:
                    issue_source_path = str(Path(issue_source_path).resolve().relative_to(root)).replace("\\", "/")
                except (OSError, ValueError):
                    issue_source_path = str(issue_source_path).replace("\\", "/")
            conn.execute(
                """INSERT INTO validation_issues
                   (issue_id, severity, code, package_id, entity_type, entity_id, source_path, message)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    issue_id,
                    issue["severity"],
                    issue["code"],
                    issue["packageId"],
                    issue["entityType"],
                    issue["entityId"],
                    issue_source_path,
                    issue["message"],
                ),
            )
        metadata = {
            "schema_version": str(SCHEMA_VERSION),
            "corpus_hash": corpus_hash,
            "data_timestamp": built_at,
            "alias_version": str(alias_version),
        }
        conn.executemany(
            "INSERT INTO schema_metadata (key, value) VALUES (?, ?)", sorted(metadata.items())
        )
        foreign_key_issues = conn.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_key_issues:
            raise PipelineError("SQLite foreign key check failed with %d issue(s)" % len(foreign_key_issues))
        conn.commit()
        counts = _database_counts(conn)
        conn.execute("VACUUM")
        conn.commit()
    except Exception:
        conn.close()
        if temp_path.exists():
            temp_path.unlink()
        raise
    finally:
        try:
            conn.close()
        except Exception:
            pass
    # 严格模式先验证候选，拒绝用错误数据覆盖上次可用主库。
    if strict and issues.counts().get("error"):
        temp_path.unlink()
        details = [f"{i['packageId']} {i['entityId']}：{i['message']}" for i in issues.items if i["severity"] == "error"]
        raise PipelineError(f"校验发现 {len(details)} 项错误，未替换主库。\n" + "\n".join(details[:10]))
    os.replace(str(temp_path), str(database_path))
    return {
        "schemaVersion": SCHEMA_VERSION,
        "dataTimestamp": built_at,
        "corpusHash": corpus_hash,
        "database": str(database_path),
        "counts": counts,
        "issuesBySeverity": issues.counts(),
    }


def _dict_rows(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def _atomic_json(path: Path, value: Any, pretty: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(path.name + ".tmp")
    payload = (
        json.dumps(value, ensure_ascii=False, indent=2) + "\n"
        if pretty
        else _json_text(value)
    )
    temp_path.write_text(payload, encoding="utf-8")
    os.replace(str(temp_path), str(path))


def _decode_json_column(row: Dict[str, Any], key: str, default: Any) -> None:
    try:
        row[key[:-5] if key.endswith("_json") else key] = json.loads(row.pop(key))
    except (KeyError, TypeError, ValueError):
        row[key[:-5] if key.endswith("_json") else key] = default


def _applicant_group(value: Any) -> str:
    normalized = str(value or "").strip().lower().replace("-", "_")
    if normalized in ("all", "international", "domestic"):
        return normalized.capitalize()
    if normalized in ("non_eu", "non_eu_eea"):
        return "Non-EU"
    if normalized in ("eu", "eu_eea"):
        return "EU"
    return "Unknown"


def _verification_status(statuses: Sequence[str]) -> str:
    """任一已展示的事实尚未核验，就不能把整个项目标为已核验。"""
    for status in ("rejected", "stale", "needs_review", "discovered", "extracted"):
        if status in statuses:
            return status
    return "verified" if statuses and all(value == "verified" for value in statuses) else "needs_review"


def _requirements_for_front(row: Optional[Mapping[str, Any]]) -> Dict[str, Optional[str]]:
    result: Dict[str, Optional[str]] = {
        "gpa": None,
        "ielts": None,
        "toefl": None,
        "gre": None,
        "gmat": None,
        "language": None,
        "academic": None,
    }
    if not row:
        return result
    try:
        tests = json.loads(str(row.get("language_tests_json") or "[]"))
    except ValueError:
        tests = []
    other_tests = []
    for test in tests if isinstance(tests, list) else []:
        if not isinstance(test, dict):
            continue
        name = str(test.get("name") or "").strip()
        score = str(test.get("min_score") or "").strip()
        if not name or not score:
            continue
        lowered = name.lower()
        if "ielts" in lowered and result["ielts"] is None:
            result["ielts"] = score
        elif "toefl" in lowered and result["toefl"] is None:
            result["toefl"] = score
        else:
            other_tests.append("%s %s" % (name, score))
    for key, label in (("gre", "GRE"), ("gmat", "GMAT")):
        status = row.get(key + "_status")
        score = row.get(key + "_min_score")
        if status in ("required", "optional"):
            suffix = "required" if status == "required" else "optional"
            result[key] = "%s %s (%s)" % (label, score, suffix) if score else "%s %s" % (label, suffix)
    if other_tests:
        result["language"] = " / ".join(other_tests)
    if row.get("academic_status") in ("required", "optional"):
        result["academic"] = row.get("academic_description")
    return result


def _build_frontend_programs(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    # 在统一视图入口排除范围外记录，避免搜索、收藏、提醒和覆盖统计各自维护规则。
    excluded = {row[0] for row in conn.execute(
        "SELECT entity_id FROM validation_issues WHERE code IN ('excluded_non_master','excluded_information_page')"
    )}
    cycles_by_project: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in _dict_rows(conn, "SELECT * FROM admission_cycles ORDER BY project_id, cycle_id"):
        cycles_by_project[row["project_id"]].append(row)
    timelines_by_cycle: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for row in _dict_rows(conn, "SELECT * FROM timelines ORDER BY project_id, cycle_id, timeline_id"):
        timelines_by_cycle[(row["project_id"], row["cycle_id"])].append(row)
    requirements_by_cycle = {
        (row["project_id"], row["cycle_id"]): row
        for row in _dict_rows(conn, "SELECT * FROM requirements ORDER BY project_id, cycle_id")
    }
    fees_by_cycle: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for row in _dict_rows(conn, "SELECT * FROM fees ORDER BY project_id, cycle_id, fee_id"):
        fees_by_cycle[(row["project_id"], row["cycle_id"])].append(row)
    source_urls = {
        (row["university_id"], row["source_id"]): row["url"]
        for row in _dict_rows(conn, "SELECT university_id, source_id, url FROM sources ORDER BY university_id, source_id")
    }
    updated_by_university = {
        row["university_id"]: row["updated_at"][:10]
        for row in _dict_rows(conn, "SELECT university_id, updated_at FROM universities")
    }

    programs: List[Dict[str, Any]] = []
    for project in _dict_rows(conn, "SELECT * FROM projects WHERE status = 'active' ORDER BY project_id"):
        if project["project_id"] in excluded:
            continue
        cycles = [row for row in cycles_by_project[project["project_id"]] if row["status"] == "current"]
        # 历史周期只进主库。配置冲突的项目不拼接两个学年的费用、要求和日期。
        if len(cycles) != 1:
            continue
        cycle = cycles[0]
        key = (project["project_id"], cycle["cycle_id"])
        university_id = project["university_id"]
        source_url = project["official_url"]
        evidence_urls = {source_url} if source_url else set()

        def evidence(source_id: Optional[str]) -> str:
            url = source_urls.get((university_id, source_id), "")
            if url:
                evidence_urls.add(url)
            return url

        evidence(cycle.get("source_id"))
        materials = json.loads(cycle.get("materials_json") or "[]")
        material_url = evidence(cycle.get("material_source_id"))
        material_status = cycle.get("material_verification_status") or "needs_review"
        statuses = [project["verification_status"] or "needs_review", cycle["verification_status"] or "needs_review"]
        if materials:
            statuses.append(material_status if material_url else "needs_review")

        requirement = requirements_by_cycle[key]
        raw_requirement = json.loads(requirement["raw_json"])
        requirement_url = evidence(requirement["source_id"])
        field_urls = {}
        requirement_statuses = [requirement["verification_status"] or "needs_review"]
        for field in REQUIREMENT_FIELDS:
            block = raw_requirement.get(field)
            if not isinstance(block, dict):
                continue
            url = evidence(block.get("source_id"))
            if url and url != requirement_url:
                field_urls[field] = url
            if block.get("verification_status"):
                requirement_statuses.append(block["verification_status"])
        if not requirement_url:
            requirement_statuses.append("needs_review")
        requirement_verification = _verification_status(requirement_statuses)
        statuses.append(requirement_verification)

        deadlines, windows, timeline, fees = [], [], [], []
        deadline_statuses = []
        for item in timelines_by_cycle.get(key, []):
            url = evidence(item["source_id"])
            status = item["verification_status"] or "needs_review"
            statuses.append(status if url else "needs_review")
            group = _applicant_group(item["applicant_group"])
            boundary = {"beforeDate": True} if item.get("before_date") else {}
            timeline.append({
                "event": item["event"], "dateType": item["date_type"],
                **boundary,
                "date": item["date"], "dateEnd": item["date_end"], "round": item["round"],
                "applicantGroup": group, "verificationStatus": status,
                "rawApplicantGroup": item["applicant_group"],
                **({"sourceUrl": url} if url else {}),
            })
            # 只有明确的申请截止日才能参与倒计时，不把补件截止或月份转成申请日。
            if item["date_type"] not in ("exact", "range") or status == "rejected":
                continue
            event = item["event"].lower()
            info = {"round": item["round"] or "Regular", "applicantGroup": group,
                    "rawApplicantGroup": item["applicant_group"]}
            is_window = event in ("application_window", "application_period", "window")
            if event in ("deadline", "application_deadline") or (is_window and item["date_type"] == "range"):
                value = item["date_end"] if item["date_type"] == "range" else item["date"]
                if value:
                    deadlines.append({**info, "date": value, **boundary})
                    deadline_statuses.append(status if url else "needs_review")
            if is_window or any(token in event for token in ("open", "start", "round")):
                if item["date"]:
                    windows.append({**info, "date": item["date"]})

        for fee in fees_by_cycle.get(key, []):
            url = evidence(fee["source_id"])
            status = fee["verification_status"] or "needs_review"
            statuses.append(status if url else "needs_review")
            fees.append({
                "type": fee["fee_type"], "amount": fee["amount"], "currency": fee["currency"],
                "period": fee["period"], "applicantGroup": _applicant_group(fee["applicant_group"]),
                "rawApplicantGroup": fee["applicant_group"],
                "condition": fee["condition"], "verificationStatus": status,
                **({"sourceUrl": url} if url else {}),
            })

        def unique_dates(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            indexed = {}
            for row in rows:
                key = (row["date"], row["round"], row["applicantGroup"], row["rawApplicantGroup"])
                # 多份证据中只要有一份明确要求在所列日期前提交，就不能提示当天仍可申请。
                if key not in indexed or row.get("beforeDate"):
                    indexed[key] = row
            return [indexed[k] for k in sorted(indexed)]

        verification = _verification_status(statuses)
        programs.append({
            "id": project["project_id"], "universityId": university_id,
            "campusId": project["campus_id"],
            "subject": project.get("subject") or "General",
            "dept": project.get("department") or "", "program": project["name"],
            "cycleId": cycle["cycle_id"],
            "timeline": sorted(timeline, key=lambda item: item["date"] or "9999"),
            "deadlines": unique_dates(deadlines), "applicationWindows": unique_dates(windows),
            "deadlineReviewed": bool(deadlines) and all(status == "verified" for status in deadline_statuses),
            "materials": materials, "materialVerificationStatus": material_status,
            **({"materialSourceUrl": material_url} if material_url else {}),
            "requirements": _requirements_for_front(requirement),
            **({"requirementNotes": requirement["notes"]} if requirement.get("notes") else {}),
            "requirementStatus": {field: requirement[field + "_status"] for field in REQUIREMENT_FIELDS},
            "requirementVerificationStatus": requirement_verification,
            **({"requirementSourceUrl": requirement_url} if requirement_url else {}),
            **({"requirementSourceUrls": field_urls} if field_urls else {}),
            "fees": fees, "sourceUrl": source_url, "evidenceUrls": sorted(evidence_urls),
            "verificationStatus": verification, "verified": verification == "verified",
            "updatedAt": updated_by_university.get(university_id) or "",
        })
    return programs


def _has_requirement(program: Mapping[str, Any]) -> bool:
    return any((program.get("requirements") or {}).values())


def _build_frontend_universities(
    conn: sqlite3.Connection,
    programs: Sequence[Mapping[str, Any]],
    aliases: Mapping[str, str],
) -> Dict[str, Dict[str, Any]]:
    subjects_by_university: Dict[str, set] = defaultdict(set)
    for program in programs:
        subject = program.get("subject")
        if subject and subject != "General":
            subjects_by_university[str(program["universityId"])].add(str(subject))
    sources_by_university: Dict[str, set] = defaultdict(set)
    for row in conn.execute("SELECT source, university_id FROM ranking_entries ORDER BY source, row_index"):
        canonical = aliases.get(row["university_id"], row["university_id"])
        sources_by_university[canonical].add(row["source"])
    result: Dict[str, Dict[str, Any]] = {}
    for row in conn.execute("SELECT * FROM universities ORDER BY university_id"):
        university_id = row["university_id"]
        canonical = aliases.get(university_id, university_id)
        result[university_id] = {
            "id": university_id,
            "name": {"en": row["name"]},
            "country": row["country"],
            "region": row["region"] or region_for(row["country"]),
            "website": row["website"],
            **({"websiteConflict": True} if row["website"] and CONFLICTING_HOMEPAGES.get(university_id) == row["website"] else {}),
            "subjects": sorted(subjects_by_university.get(canonical, set()) | subjects_by_university.get(university_id, set())),
            "sources": sorted(sources_by_university.get(canonical, set())),
        }
    # 旧版主库没有此表，仍可只读导出，不把本届指南带入下一届项目。
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admission_guides'").fetchone():
        current = {(aliases.get(p["universityId"], p["universityId"]), p["cycleId"]) for p in programs}
        for item in conn.execute("""
            SELECT g.*, s.url, s.retrieved_at, s.verification_status FROM admission_guides g
            JOIN sources s USING(university_id, source_id)
            WHERE s.verification_status IN ('needs_review','extracted','verified')
            ORDER BY g.university_id, g.cycle_id, g.source_id
        """):
            uid = aliases.get(item["university_id"], item["university_id"])
            if (uid, item["cycle_id"]) in current:
                result[uid].setdefault("admissionGuides", []).append({
                    "cycleId": item["cycle_id"], "summary": item["summary"], "url": item["url"],
                    "retrievedAt": item["retrieved_at"], "verificationStatus": item["verification_status"],
                })
    return result


def _build_coverage(
    universities: Mapping[str, Mapping[str, Any]],
    programs: Sequence[Mapping[str, Any]],
    aliases: Mapping[str, str],
    data_timestamp: str,
) -> List[Dict[str, Any]]:
    by_canonical: Dict[str, List[Mapping[str, Any]]] = defaultdict(list)
    for program in programs:
        canonical = aliases.get(str(program["universityId"]), str(program["universityId"]))
        by_canonical[canonical].append(program)
    rows: List[Dict[str, Any]] = []
    for university_id in sorted(universities):
        university = universities[university_id]
        canonical = aliases.get(university_id, university_id)
        group = by_canonical.get(canonical, [])
        deadline_count = sum(1 for program in group if program.get("deadlines"))
        requirement_count = sum(1 for program in group if _has_requirement(program))
        verified_count = sum(1 for program in group if program.get("verified"))
        if not group:
            status, completeness = "pending", 0
        else:
            completeness = round(
                sum(
                    (40 if program.get("deadlines") else 0)
                    + (40 if _has_requirement(program) else 0)
                    + (20 if program.get("verified") else 0)
                    for program in group
                )
                / len(group)
            )
            status = "verified" if verified_count == len(group) else (
                "extracted" if deadline_count or requirement_count else "partial"
            )
        website = str(university.get("website") or "")
        host = urlparse(website).netloc if website.startswith("http") else ""
        rows.append(
            {
                "universityId": university_id,
                "name": (university.get("name") or {}).get("en", university_id),
                "country": university.get("country") or "",
                "region": university.get("region") or "",
                "status": status,
                "programCount": len(group),
                "deadlineCount": deadline_count,
                "requirementCount": requirement_count,
                "verifiedCount": verified_count,
                "completeness": completeness,
                "officialDomains": [host] if host else [],
                "indexUrl": website,
                "updatedAt": data_timestamp[:10],
            }
        )
    return rows


def export_database(
    root: Path = ROOT,
    database_path: Optional[Path] = None,
    generated_dir: Optional[Path] = None,
    frontend_dir: Optional[Path] = None,
    write_frontend: bool = True,
    *,
    strict: bool = False,
) -> Dict[str, Any]:
    root = root.resolve()
    database_path = (database_path or root / "normalized" / "rankingselect.sqlite").resolve()
    generated_dir = (generated_dir or root / "generated").resolve()
    frontend_dir = frontend_dir.resolve() if frontend_dir is not None else (root / "frontend" / "public" / "data").resolve()
    if not database_path.is_file():
        raise PipelineError("database does not exist: %s" % database_path)

    conn = sqlite3.connect("file:%s?mode=ro" % database_path.as_posix(), uri=True)
    conn.row_factory = sqlite3.Row
    try:
        metadata = dict(conn.execute("SELECT key, value FROM schema_metadata ORDER BY key"))
        foreign_key_issues = conn.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_key_issues:
            raise PipelineError("refusing to export a database with foreign key violations")
        counts = _database_counts(conn)
        aliases = {
            row["alias_id"]: row["canonical_id"]
            for row in conn.execute("SELECT alias_id, canonical_id FROM university_aliases ORDER BY alias_id")
        }
        reasons = {
            row["alias_id"]: row["reason"]
            for row in conn.execute("SELECT alias_id, reason FROM university_aliases WHERE reason <> '' ORDER BY alias_id")
        }
        programs = _build_frontend_programs(conn)
        universities = _build_frontend_universities(conn, programs, aliases)
        coverage = _build_coverage(universities, programs, aliases, metadata["data_timestamp"])

        ranking_documents: Dict[str, List[Dict[str, Any]]] = {}
        for source in RANKING_SOURCES:
            ranking_documents[source] = [
                {
                    "rank": row["rank"],
                    "universityId": row["university_id"],
                    "name": row["name"],
                    "country": row["country"],
                    "score": row["score"],
                    "year": row["edition"],
                }
                for row in conn.execute(
                    "SELECT * FROM ranking_entries WHERE source = ? ORDER BY row_index", (source,)
                )
            ]
        issue_counts = dict(
            conn.execute(
                "SELECT severity, COUNT(*) FROM validation_issues GROUP BY severity ORDER BY severity"
            ).fetchall()
        )
        if strict and issue_counts.get("error"):
            raise PipelineError("主库包含校验错误，严格模式拒绝覆盖已发布的 JSON")
        unknown_timelines = conn.execute(
            "SELECT COUNT(*) FROM timelines WHERE date_type = 'unknown'"
        ).fetchone()[0]
        programs_with_deadline = sum(1 for program in programs if program.get("deadlines"))
        programs_with_requirement = sum(1 for program in programs if _has_requirement(program))
        programs_verified = sum(1 for program in programs if program.get("verified"))
        exclusions = dict(conn.execute(
            "SELECT code, COUNT(*) FROM validation_issues "
            "WHERE code IN ('excluded_non_master','excluded_information_page') GROUP BY code"
        ))
        data_manifest = {
            "schemaVersion": int(metadata["schema_version"]),
            "dataTimestamp": metadata["data_timestamp"],
            "corpusHash": metadata["corpus_hash"],
            "sourceOfTruth": "normalized/rankingselect.sqlite",
            "counts": counts,
            "quality": {
                "issuesBySeverity": issue_counts,
                "unknownTimelines": unknown_timelines,
                "unknownTimelinePercent": round(unknown_timelines * 100 / max(counts["timelines"], 1), 2),
                "programsWithDeadline": programs_with_deadline,
                "programsWithRequirement": programs_with_requirement,
                "universitiesWithGuides": sum(bool(u.get("admissionGuides")) for u in universities.values()),
                "currentPrograms": len(programs),
                "excludedPrograms": sum(exclusions.values()),
                "excludedByReason": exclusions,
                "programsWithMaterials": sum(bool(p["materials"]) for p in programs),
                "programsWithFeeAmount": sum(any(f["amount"] is not None for f in p["fees"]) for p in programs),
                "programsWithReviewedDeadline": sum(p["deadlineReviewed"] for p in programs),
                "currentCycles": sorted({p["cycleId"] for p in programs}),
                "timelineByDateType": dict(sorted(Counter(
                    t["dateType"] for p in programs for t in p["timeline"]
                ).items())),
                "programsVerified": programs_verified,
            },
        }
        # 检查时间并不意味着榜单或学校有更新，运行状态只进入报告。
        refresh_path = root / "raw" / "rankings" / "refresh-status.json"
        if refresh_path.is_file():
            refresh = json.loads(refresh_path.read_text(encoding="utf-8"))
            if not isinstance(refresh, dict) or refresh.get("schemaVersion") != 1 or not isinstance(refresh.get("sources"), dict):
                raise PipelineError("榜单刷新状态文件不符合 v1 契约")
            data_manifest["rankingRefresh"] = refresh
        alias_document = {
            "version": int(metadata.get("alias_version", "1")),
            "generatedAt": metadata["data_timestamp"],
            "canonicalById": aliases,
            "reasonById": reasons,
        }

        normalized_projects = _dict_rows(conn, "SELECT * FROM projects ORDER BY project_id")
        for row in normalized_projects:
            _decode_json_column(row, "teaching_language_json", [])
        normalized_cycles = _dict_rows(conn, "SELECT * FROM admission_cycles ORDER BY project_id, cycle_id")
        for row in normalized_cycles:
            _decode_json_column(row, "materials_json", [])
        normalized_requirements = _dict_rows(conn, "SELECT * FROM requirements ORDER BY project_id, cycle_id")
        for row in normalized_requirements:
            _decode_json_column(row, "language_tests_json", [])
            _decode_json_column(row, "raw_json", {})
        normalized_reviews = _dict_rows(conn, "SELECT * FROM reviews ORDER BY university_id, review_id")
        for row in normalized_reviews:
            _decode_json_column(row, "rejected_source_ids_json", [])

        generated_documents = {
            "universities.json": universities,
            "projects.json": normalized_projects,
            "programs.json": programs,
            "program_coverage.json": coverage,
            "admission_cycles.json": normalized_cycles,
            "timelines.json": _dict_rows(conn, "SELECT * FROM timelines ORDER BY project_id, cycle_id, timeline_id"),
            "requirements.json": normalized_requirements,
            "fees.json": _dict_rows(conn, "SELECT * FROM fees ORDER BY project_id, cycle_id, fee_id"),
            "sources.json": _dict_rows(conn, "SELECT * FROM sources ORDER BY university_id, source_id"),
            "reviews.json": normalized_reviews,
            "university_aliases.json": alias_document,
            "validation_issues.json": _dict_rows(conn, "SELECT * FROM validation_issues ORDER BY issue_id"),
            "data-manifest.json": data_manifest,
            "build_report.json": data_manifest,
        }
        for filename, document in generated_documents.items():
            _atomic_json(generated_dir / filename, document)
        for source, document in ranking_documents.items():
            _atomic_json(generated_dir / "rankings" / (source + ".json"), document)

        if write_frontend:
            frontend_documents = {
                "universities.json": universities,
                "programs.json": programs,
                "program_coverage.json": coverage,
                "university_aliases.json": alias_document,
                "data-manifest.json": data_manifest,
            }
            for filename, document in frontend_documents.items():
                _atomic_json(frontend_dir / filename, document)
            for source, document in ranking_documents.items():
                _atomic_json(frontend_dir / "rankings" / (source + ".json"), document, pretty=True)
    finally:
        conn.close()
    return data_manifest


def run_all(
    root: Path = ROOT,
    database_path: Optional[Path] = None,
    generated_dir: Optional[Path] = None,
    frontend_dir: Optional[Path] = None,
    write_frontend: bool = True,
    *,
    strict: bool = False,
) -> Dict[str, Any]:
    build_database(root, database_path, strict=strict)
    return export_database(root, database_path, generated_dir, frontend_dir, write_frontend, strict=strict)


def _print_report(report: Mapping[str, Any]) -> None:
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build and export RankingSelect's canonical data pipeline.")
    parser.add_argument("command", choices=("validate", "build", "export", "all"), nargs="?", default="all")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--database", type=Path, default=None)
    parser.add_argument("--generated-output", type=Path, default=None)
    parser.add_argument("--frontend-output", type=Path, default=None)
    parser.add_argument("--no-frontend", action="store_true")
    parser.add_argument("--strict", action="store_true", help="return non-zero when validation errors exist")
    args = parser.parse_args(argv)
    print(f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] 数据流水线：{args.command}", file=sys.stderr)
    root = args.root.resolve()
    database = args.database or root / "normalized" / "rankingselect.sqlite"
    generated = args.generated_output or root / "generated"
    frontend: Optional[Path]
    if args.no_frontend:
        frontend = None
    else:
        frontend = args.frontend_output or root / "frontend" / "public" / "data"

    if args.command == "validate":
        with tempfile.TemporaryDirectory(prefix="rankingselect-validate-") as temp_dir:
            temp_root = Path(temp_dir)
            report = build_database(root, temp_root / "rankingselect.sqlite", strict=args.strict)
    elif args.command == "build":
        report = build_database(root, database, strict=args.strict)
    elif args.command == "export":
        report = export_database(root, database, generated, frontend, not args.no_frontend, strict=args.strict)
    else:
        report = run_all(root, database, generated, frontend, not args.no_frontend, strict=args.strict)
    _print_report(report)
    issue_counts = report.get("issuesBySeverity") or (report.get("quality") or {}).get("issuesBySeverity") or {}
    return 1 if args.strict and issue_counts.get("error", 0) else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except PipelineError as exc:
        print(f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] {exc}", file=sys.stderr)
        sys.exit(1)
