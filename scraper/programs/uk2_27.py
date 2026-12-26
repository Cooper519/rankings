"""剑桥、伦敦政经和华威 27fall：从官方目录发现课程、缓存证据并离线提取。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
import json
import argparse
from pathlib import Path
import re
import time
from urllib.parse import urlsplit, urljoin

from lxml import html
import requests

from scraper.programs.monitor_admissions import digest, missing_fields

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "raw" / "universities"
CACHE = ROOT / "scraper" / "raw" / "uk227"
SITES = {
    "ox": ("u_university_of_oxford", "https://www.ox.ac.uk", "/admissions/graduate/courses/find-your-course"),
    "cam": ("u_university_of_cambridge", "https://www.postgraduate.study.cam.ac.uk", "/courses"),
    "imp": ("u_imperial_college_london", "https://www.imperial.ac.uk", "/study/courses/postgraduate-taught/"),
    "lse": ("u_london_school_of_economics_and_political_science", "https://www.lse.ac.uk", "/study-at-lse/graduate"),
    "kcl": ("u_kings_college_london", "https://www.kcl.ac.uk", "/study/postgraduate-taught/courses"),
    "war": ("u_university_of_warwick", "https://warwick.ac.uk", "/study/postgraduate/courses/"),
}


def log(*args):
    print(datetime.now().isoformat(timespec="seconds"), *args, flush=True)


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def tidy(s):
    return " ".join(s.replace("\u200b", "").replace("\xad", "").split())


def text(node):
    return tidy(" ".join(node.itertext()))


def get(site, name, url):
    """按校限制跳转；只写一次，不把失败页面当可用课程。"""
    folder = CACHE / site
    folder.mkdir(exist_ok=True, parents=True)
    header = folder / (name + ".json")
    if header.exists():
        return read(header)
    meta = {"requested_url": url, "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    try:
        for _ in range(5):
            hosts = {urlsplit(SITES[site][1]).netloc}
            if site == "war":
                hosts.add("sitebuilder.warwick.ac.uk")
            if urlsplit(url).scheme != "https" or urlsplit(url).netloc not in hosts:
                raise ValueError("非本校 HTTPS 域名")
            r = requests.get(url, timeout=13, allow_redirects=False,
                             headers={"User-Agent": "RankingSelect/1.0 (graduate admissions research)"})
            meta.update(url=url, status=r.status_code, content_type=r.headers.get("Content-Type"))
            if r.is_redirect:
                url = urljoin(url, r.headers["location"])
                continue
            r.raise_for_status()
            body = r.content
            if len(body) > 4_000_000:
                raise ValueError("超出归档限制")
            with (folder / f"{name}.gz").open("xb") as f:
                f.write(gzip.compress(body, mtime=0))
            meta["content_hash"] = digest(body)
            break
        else:
            raise ValueError("跳转过多")
    except (requests.RequestException, ValueError) as exc:
        meta["error"] = str(exc)[:160]
    write(header, meta)
    return meta


def body(site, key):
    return gzip.decompress((CACHE / site / f"{key}.gz").read_bytes())


def discover(site):
    _, base, index = SITES[site]
    for key, path in [("index", index), ("map", "/sitemap.xml")]:
        meta = get(site, key, base + path)
        log(site, key, meta.get("status"), meta.get("error"))
        if meta.get("status") in (403, 429):
            return
        time.sleep(0.8)


def run(fn, sites=SITES):
    with ThreadPoolExecutor(max_workers=6) as workers:
        list(workers.map(fn, sites))


def catalog(site):
    """仅使用官方目录明确列出的硕士学位。"""
    result = {}
    if site == "war":
        for item in json.loads(body(site, "courses"))["items"]:
            if "Visibility: Hidden" in item["categories"] or not re.search(
                r"\b(MSc|MA|MRes|LLM|MFA|MPhil|MPH|MBA|MMus)\b", item["title"]
            ):
                continue
            links = html.fromstring(item["content"]).xpath("//h3/a/@href")
            if links:
                url = urljoin(SITES[site][1] + SITES[site][2], links[0])
                key = urlsplit(url).path.rstrip("/").split("/")[-1]
                if re.fullmatch("[a-z0-9_-]+", key):
                    result[key] = url
        return result
    for f in sorted((CACHE / site).glob("index*.gz")):
        doc = html.fromstring(body(site, f.stem))
        for a in doc.xpath("//a[@href]"):
            url = urljoin(SITES[site][1], a.get("href"))
            key = urlsplit(url).path.rstrip("/").split("/")[-1]
            if site == "cam" and "/courses/directory/" in url and "Master" in text(a.getparent().getparent()):
                result[key] = url
            if site == "lse" and "/study-at-lse/graduate/" in url.lower() and re.match(r"(msc-|ma-|mpa-|llm-|mres-)", key):
                result[key] = url
            if site == "kcl" and "/study/postgraduate-taught/courses/" in url and re.search(r"\b(MSc|MA|MRes|LLM)\b", text(a)):
                result[key] = url
    return result


def fetch_catalog(site):
    """课程列表来自院校目录的公开链接或校方页面直接使用的数据入口。"""
    discover(site)
    base = SITES[site][1]
    if site == "war":
        get(site, "courses", "https://sitebuilder.warwick.ac.uk/sitebuilder2/api/dataentry/entries.json"
            "?page=%2Fstudy%2Fpostgraduate%2Fcourses%2Fcourse-list")
    if site == "lse":
        get(site, "index1", base + "/study-at-lse/Graduate/Available-programmes")
    if site == "cam":
        pages = html.fromstring(body(site, "index")).xpath('//a[starts-with(@href,"?page=")]/@href')
        for n in range(1, max(int(url.split("=")[1]) for url in pages) + 1):
            time.sleep(.8)
            meta = get(site, f"index{n}", base + f"/courses?page={n}")
            if meta.get("status") in (403, 429):
                return
    collect(site)


def collect(site):
    items = catalog(site)
    log(site, "课程数", len(items))
    for i, (key, url) in enumerate(items.items()):
        for part in (["requirements", "apply"] if site == "cam" else [""]):
            name = key + ("_" + part if part else "")
            if (CACHE / site / f"{name}.json").exists():
                continue
            meta = get(site, name, url + ("/" + part if part else ""))
            if meta.get("status") in (403, 429):
                log(site, "访问限制，停止", meta)
                return
            time.sleep(.75)
        if i % 20 == 0:
            log(site, i + 1, key)


def visible(site, key):
    d = html.fromstring(body(site, key).decode("utf8"))
    for el in d.xpath("//style|//script|//nav|//noscript|//svg|//footer|//template"):
        el.drop_tree()
    return d


def first(d, xpath):
    nodes = d.xpath(xpath)
    return text(nodes[0]) if nodes else ""


def official(site, key, markers, title):
    data = body(site, key)
    info = read(CACHE / site / f"{key}.json")
    sid = "src_uk27_" + info["content_hash"][7:23]
    page = dict(info, title=title, source_id=sid, markers=markers,
                file="27fall/" + sid + ".html.gz", verification_status="extracted")
    missing = missing_fields(page, data)
    if missing:
        raise ValueError("缺少可复查证据：" + ",".join(missing))
    return page


def event(kind, value, source, label):
    return dict(timeline_id=kind + "_27", event=kind, date_type="exact" if value else "rolling",
                date=value, date_end=None, applicant_group="unknown", round=label, source_id=source,
                verification_status="extracted")


def cambridge_checklist(app):
    """只取本专业的申请清单；后面的 Gates Cambridge 奖学金有单独材料。"""
    items, markers = [], []
    for li in app.xpath('//h2[contains(.,"Things You")]/following-sibling::ul[1]/li'):
        name = first(li, './strong[1]|./div/strong[1]')
        if not name:
            continue
        markers.append(name)
        label = name.removeprefix("Core - ").replace("(document upload)", "（上传文件）")
        label = re.sub(r"\((\d+) characters\)", r"（\1 字符）", label)
        label = re.sub(r"\(optional\)", "（可选）", label, flags=re.I).replace("(mandatory)", "（必交）")
        if name == "Evidence of competence in English":
            markers.append("If required")
            label = "英语能力证明（如适用）"
        elif name == "Economics - GRE Questions":
            markers.append("Applicants whose previous university training has been in countries outside the UK "
                           "or part of the University of London International Programme MUST submit the results of a recent GRE test.")
            label = "近期 GRE 成绩（此前在英国以外接受大学教育，或就读伦敦大学国际项目者须交）"
        elif name == "JBS - GMAT or GRE Upload":
            markers.append("The submission of a GMAT or GRE score is optional.")
            label = "GMAT 或 GRE 成绩（可选）"
        items.append(label)
    return list(dict.fromkeys(items)), list(dict.fromkeys(markers))


def cambridge_scores(tags):
    """总分保留在考试字段；逐项按官网顺序核实，避免把阅读低一档写成全项同分。"""
    notes = []
    for key in ("IELTS", "TOEFL iBT"):
        for raw in tags.get(key, []):
            m = re.search(r"Listening ([\d.]+) Writing ([\d.]+) Reading ([\d.]+) Speaking ([\d.]+) Total", raw)
            if m:
                scores = m.groups()
                subs = f"各项 {scores[0]}" if len(set(scores)) == 1 else "、".join(
                    f"{name} {score}" for name, score in zip(["听力", "写作", "阅读", "口语"], scores))
                notes.append(f"{key}：{subs}")
    return "；".join(notes)


def extract(site, key):
    """逐项目锁定 2027 秋季证据；资助、补件和其他学期不计为申请截止。"""
    d = visible(site, key)
    s = text(d)
    title = first(d, "//h1")
    degree = re.search(r"\b(MPhil|MSt|MSc|MASt|MRes|LLM|MCL|MBA|MPA|MA|MPH|MFA|MMus)\b", title)
    if not degree or not title or len(title) > 170:
        return
    tags, tests, materials, fees, dates = {}, [], [], [], []
    academic = ""
    add_page = None
    if site == "cam":
        m = re.search(r"Michaelmas 2027 (?:\(Closed\) )?Applications open ([A-Za-z.]+ \d+, 2026) Application deadline ([A-Za-z.]+ \d+, 202[67]) Course starts ([A-Za-z.]+ \d+, 2027)", s)
        if not m or not m[3].startswith(("Sep", "Oct")):
            return
        tags["timeline"] = [m[0]]
        for typ, val in zip(("application_open", "application_deadline"), m.groups()):
            raw = val[:3] + " " + val.split(" ", 1)[1]
            dates.append((typ, datetime.strptime(raw, "%b %d, %Y").date().isoformat(), "Michaelmas 2027"))
        academic = first(d, '//h2[contains(.,"Expected Academic")]/following-sibling::p[1]')
        extra = first(d, '//h2[contains(.,"Expected Academic")]/following-sibling::div[1]/p[1]')
        if extra and len(extra) <= 420 and "degree" in extra.lower() and academic:
            tags["academic"] = [academic]
            tags["academic_subject"] = [extra]
            academic += " " + extra
        for exam, code in [("IELTS (Academic)", "IELTS"), ("TOEFL Internet Score", "TOEFL iBT")]:
            match = re.search(re.escape(exam) + r" Element Score (?:\w+ [\d.]+ ){4}Total (\d+(?:\.\d+)?)", s)
            if match:
                tags[code] = [match[0]]
                tests.append(dict(name=code, min_score=match[1]))
        apply_key = key.replace("_requirements", "_apply")
        if (CACHE / site / f"{apply_key}.gz").is_file():
            app = visible(site, apply_key)
            if first(app, "//h1") == title and m[0] in text(app):
                materials, snippets = cambridge_checklist(app)
                if materials:
                    add_page = official(site, apply_key, {"materials": snippets, "cycle": ["Michaelmas 2027"]}, title)
    elif site == "lse":
        m = re.search(r"Academic year 2027/28 Start date [^£]{0,95}(?:September|October) 2027", s)
        if not m:
            return
        tags["cycle"] = [m[0]]
        entry = d.xpath('//h2[contains(.,"Entry requirements")]/ancestor::section[1]')
        if entry:
            academic = first(entry[0], ".//p|.//li")
        if not re.search(r"honours|degree|undergraduate|2:1|equivalent", academic, re.I):
            academic = ""
        rolling = re.search(r"Application deadline (?:None [–-] )?rolling admissions", s, re.I)
        if rolling:
            tags["timeline"] = [rolling[0]]
            dates.append(("application_deadline", None, "滚动申请"))
        for label, group in [("Home", "domestic"), ("Overseas", "international")]:
            match = re.search(rf"{label} £([\d,]+) {label} student fee \(students starting in 2027/28\)", s)
            first_year = re.search(rf"{label} Year 1 \(2027/28\): {label} students: £([\d,]+)", s)
            if match or first_year:
                paid = match or first_year
                tags["tuition_" + label] = [paid[0]]
                fees.append(dict(fee_id="tuition_" + group, type="tuition", amount=paid[1].replace(",", ""),
                                 currency="GBP", period="per_program" if match else "first_year",
                                 applicant_group=group, condition=paid[0], verification_status="extracted"))
        for el in d.xpath('//li[contains(.,"statement of academic purpose")]/parent::ul[1]/li'):
            name = text(el).rstrip(".")
            if name.lower() in {"statement of academic purpose", "two references", "two academic references", "cv"}:
                materials.append(name)
        if materials:
            tags["materials"] = list(dict.fromkeys(materials))
    elif site == "war":
        m = re.search(r"Start date \d+ (September|October) 2027 Study location [^£]{0,65} Qualification Master", s)
        if not m:
            return
        tags["cycle"] = [m[0]]
        entry = s.split("Additional requirements Minimum requirements ", 1)
        if len(entry) == 2:
            section = entry[1].split("English language requirements", 1)[0]
            academic = re.split(r"(?<=\.) ", section)[0].strip()
        if not re.search(r"degree|undergraduate|2:1|2:2|equivalent", academic, re.I):
            academic = ""
        match = re.search(r"This course requires the following Band \w IELTS overall score of (\d\.\d)[^.]{0,70}\d\.\d", s)
        if match:
            tags["IELTS"] = [match[0]]
            tests.append(dict(name="IELTS", min_score=match[1]))
        # 学校通用的 on-time 日期之后仍接受迟交，不当成本项目最终截止。
    if not academic and not tests and not dates and not fees:
        return
    if academic and len(academic) <= 650:
        tags.setdefault("academic", [academic])
    else:
        academic = ""
    page = official(site, key, tags, title)
    sid = page["source_id"]
    req = dict(language=dict(status="required" if tests else "unknown", tests=tests),
               academic=dict(status="required" if academic else "unknown", description=academic or None),
               gre=dict(status="unknown", min_score=None), gmat=dict(status="unknown", min_score=None),
               notes=cambridge_scores(tags) if site == "cam" else "", verification_status="extracted", source_id=sid)
    if add_page and "JBS - GMAT or GRE Upload" in add_page["markers"]["materials"]:
        for field in ("gre", "gmat"):
            req[field].update(status="optional", source_id=add_page["source_id"], verification_status="extracted")
    cycle = dict(cycle_id="27fall", academic_year=2027, entry_term="fall", status="current",
                 timelines=[event(kind, date, sid, label) for kind, date, label in dates],
                 fees=[dict(f, source_id=sid) for f in fees], requirements=req,
                 source_id=sid, verification_status="extracted")
    if materials:
        cycle.update(materials=list(dict.fromkeys(materials)), material_source_id=(add_page or page)["source_id"],
                     material_verification_status="extracted")
    return title, degree[1], cycle, [page] + ([add_page] if add_page else [])


def identity(name):
    """兼容学位在前或在后的写法，不使用模糊匹配。"""
    return tuple(sorted(re.findall(r"[a-z0-9]+", re.sub(r"\bin\b", "", name.lower()))))


def save(site, apply=False):
    uid, base, _ = SITES[site]
    folder = RAW / uid
    files = {n: folder / f"{n}.json" for n in ["manifest", "projects", "sources", "reviews"]}
    docs = {n: read(p) if p.exists() else [] for n, p in files.items()}
    projects, sources = docs["projects"], docs["sources"]
    lookup = {identity(p["name"]): p for p in projects}
    old_ids = {p["project_id"] for p in projects}
    urls = {p["official_url"] for p in projects}
    aliases = read(ROOT / "raw" / "university_aliases.json")["canonicalById"]
    alias_names = set()
    for school, canonical in aliases.items():
        path = RAW / school / "projects.json"
        if canonical == uid and school != uid and path.exists():
            alias_names.update(identity(p["name"]) for p in read(path))
    evidence, ids, issues, pending = [], [], [], {}
    summary = dict(added=0, enriched=0, deadlines=0, rolling=0, academic=0, scores=0, fees=0, materials=0)
    existing_sources = {r["source_id"] for r in sources}
    for path in sorted((CACHE / site).glob("*.gz")):
        key = path.stem
        if key.startswith("index") or key in {"map", "search", "courses"} or (site == "cam" and not key.endswith("_requirements")):
            continue
        try:
            record = extract(site, key)
        except (ValueError, UnicodeError, OSError) as error:
            issues.append(dict(key=key, reason=str(error)))
            continue
        if not record:
            issues.append(dict(key=key, reason="无可确认的目标学期或硕士申请字段"))
            continue
        name, degree, cycle, pages = record
        ident = identity(name)
        url = pages[0]["url"]
        if url in urls:
            continue
        old = lookup.get(ident)
        if old:
            prev = old["admission_cycles"][0]
            prior = prev["requirements"]
            if (old["project_id"] not in old_ids or old["project_id"] in ids
                    or prev["cycle_id"] != "27fall" or prev["fees"] or prev.get("materials")
                    or any(t["date_type"] != "unknown" for t in prev["timelines"])
                    or prior["academic"].get("description") or prior["language"].get("tests")
                    or old.get("verification_status") == "verified"):
                issues.append(dict(key=key, reason="同名项目已有内容，交人工审核"))
                continue
            project = old
            new = cycle["requirements"]
            for field in ["academic", "language", "gre", "gmat"]:
                if new[field]["status"] != "unknown":
                    prior[field].update(new[field], source_id=new[field].get("source_id", cycle["source_id"]),
                                        verification_status="extracted")
            if new["notes"]:
                prior["notes"] = "；".join(filter(None, [prior.get("notes"), new["notes"]]))
            prev["timelines"].extend(cycle["timelines"])
            prev["fees"].extend(cycle["fees"])
            for field in ("materials", "material_source_id", "material_verification_status"):
                if field in cycle:
                    prev[field] = cycle[field]
            summary["enriched"] += 1
        else:
            if ident in alias_names:
                issues.append(dict(key=key, reason="别名包已有同名项目，避免重复建档"))
                continue
            code = re.sub("[^a-z0-9]+", "_", name.lower()).strip("_")
            pid = f"{uid}_main_{code}"
            if pid in old_ids or pid in ids:
                issues.append(dict(key=key, reason="项目 ID 待消歧"))
                continue
            project = dict(project_id=pid, university_id=uid, campus_id="main",
                           normalized_program_code=code, name=name, degree=degree, official_url=url,
                           admission_cycles=[cycle], status="active", verification_status="extracted")
            projects.append(project)
            lookup[ident] = project
            summary["added"] += 1
        urls.add(url)
        ids.append(project["project_id"])
        for page in pages:
            sid = page["source_id"]
            if sid in existing_sources:
                raise ValueError(f"来源冲突：{sid}")
            existing_sources.add(sid)
            page["project_id"] = project["project_id"]
            evidence.append(page)
            snippet = " · ".join(m for group in page["markers"].values() for m in group)
            sources.append(dict(source_id=sid, source_type="official_web", evidence_text=snippet,
                                **{f: page[f] for f in ("title", "url", "retrieved_at", "content_hash", "verification_status")}))
            origin = key if page is pages[0] else key.replace("_requirements", "_apply")
            pending[sid] = CACHE / site / (origin + ".gz")
        summary["deadlines"] += any(t["date_type"] == "exact" and "deadline" in t["event"] for t in cycle["timelines"])
        summary["rolling"] += any(t["date_type"] == "rolling" for t in cycle["timelines"])
        summary["academic"] += bool(cycle["requirements"]["academic"]["description"])
        summary["scores"] += bool(cycle["requirements"]["language"]["tests"])
        summary["fees"] += len(cycle["fees"])
        summary["materials"] += bool(cycle.get("materials"))
    log(site, summary, "来源", len(evidence), "待查", len(issues))
    if not apply or not ids:
        return
    dest = folder / "raw"
    manifest = dest / "27fall_evidence.json"
    if manifest.exists():
        raise FileExistsError("批次已归档，不可覆盖已有证据")
    stamp = max(p["retrieved_at"] for p in evidence)
    previous_manifest = dict(docs["manifest"])
    if not docs["manifest"]:
        docs["manifest"] = dict(schema_version=1, university_id=uid, country="United Kingdom",
                                name="London School of Economics and Political Science", website=base + "/")
    docs["manifest"].update(package_version=stamp[:10].replace("-", ".") + ".1", updated_at=stamp[:10])
    # 旧转换器名称只在历史清单中保留；保留原 ID 与来源，补充历史记录缺失的结构键。
    if docs["manifest"].get("converter") == "manual-webfetch-v1":
        del docs["manifest"]["converter"]
    for project in projects:
        if project["project_id"] not in old_ids:
            continue
        for c in project["admission_cycles"]:
            if c["requirements"]:
                c["requirements"].setdefault("notes", "")
            for i, t in enumerate(c["timelines"], 1):
                t.setdefault("timeline_id", f"legacy_{i}")
                if t["applicant_group"] is None:
                    t["applicant_group"] = "unknown"
    (dest / "27fall").mkdir(parents=True, exist_ok=True)
    for sid, src in pending.items():
        with (dest / "27fall" / f"{sid}.html.gz").open("xb") as out:
            out.write(src.read_bytes())
    write(manifest, dict(schema_version=1, cycle_id="27fall", university_id=uid, captured_at=stamp,
                         status="needs_review", project_ids=ids, pages=evidence, issues=issues,
                         previous_manifest=previous_manifest, summary=summary,
                         next_action="人工核对项目、来源与申请人群"))
    for n, path in files.items():
        if n != "reviews" or not path.exists():
            write(path, docs[n])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sites", nargs="+", choices=("cam", "lse", "war"))
    parser.add_argument("--fetch", action="store_true", help="从官方目录获取尚未缓存的页面")
    parser.add_argument("--apply", action="store_true", help="归档已核查的缓存批次，不覆盖已有证据")
    args = parser.parse_args()
    for site in args.sites:
        if args.fetch:
            fetch_catalog(site)
        save(site, args.apply)
