"""按冻结的学校首页队列刷新专业映射。目录候选永不作为项目正式来源。"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit

from scraper.programs.monitor_admissions import ROOT, archive_suffix, is_pdf, now, visible_text

DATA = ROOT.parents[1] / "frontend/public/data"
OUTPUT = ROOT.parent / "admissions/27fall/mapping.csv"
SEED = ("项目ID", "原院校ID", "原项目", "原校址", "目录或查找入口", "待核候选", "核对说明", "招生限制", "要求适用层级")
RESULT = {(True, True): "两项已补", (True, False): "仅补要求",
          (False, True): "仅补精确投递日", (False, False): "仍缺两项"}
REGISTRIES = {"www.nzqa.govt.nz", "universitats.gencat.cat", "alis.alberta.ca", "caqc.alberta.ca",
              "www.hkqr.gov.hk"}
ACCREDITORS = {"arb.org.uk", "www.engc.org.uk", "www.hcpc-uk.org", "antrag.akkreditierungsrat.de",
               "www.caa.ae", "www.gtcs.org.uk", "www.snb.gov.sg"}
# 名单仅说明认可某项资历，不等同于课程认证。政府共用文件服务器须核对具体原件。
RECOGNITION_LISTS = {
    "https://www.boa.gov.sg/register/recognised-schools/",
    "https://isomer-user-content.by.gov.sg/77/f6a3b0cf-e341-4213-b3af-132607a711e9/"
    "List%20of%20Displayable%20Additional%20Qualifications.pdf",
}
SCOPES = {"专业或方向", "院系通用", "校级或平台通用", "待核范围"}


def read(path):
    return json.loads(path.read_bytes())


@lru_cache(maxsize=1)
def applicant_groups():
    """专业表和日历共用标签；不根据日期推断签证、国籍或学历。"""
    return read(DATA.parents[1] / "src/data/applicant-groups.json")


def audience(event):
    raw = event.get("rawApplicantGroup")
    group = event.get("applicantGroup") or ""
    labels = applicant_groups()
    if raw:
        return labels.get(raw, raw)
    return labels.get(group.lower().replace("-", "_"), group)


def round_label(event):
    """与详情页一致，轮次说明已经包含完整人群时不再重复。"""
    group = audience(event)
    detail = event.get("round") or ""
    if detail.startswith(group):
        return detail
    return " · ".join(filter(None, [group, detail]))


def index(rows, key):
    result = {}
    for row in rows:
        value = row[key]
        if not value or value in result:
            raise ValueError(f"{key} 缺失或重复：{value}")
        result[value] = row
    return result


@lru_cache(maxsize=8)
def links(path, url, pdf, sitemap, studyprogrammes=False):
    hrefs = set()
    visible_text({"url": url, "sitemap": sitemap, "studyprogrammes": studyprogrammes,
                  "content_type": "application/pdf" if pdf else "text/html"},
                 gzip.decompress(path.read_bytes()), hrefs=hrefs)
    return {urljoin(url, href) for href in hrefs}


def evidence(folder, ids):
    """按物理校包关联，不能用另一个别名包或同校其他项目的同名字段顶替。"""
    sources = index(read(folder / "sources.json"), "source_id")
    result = defaultdict(list)
    # 院系条件、校级语言与日期可复用同校早期归档。只认当前项目明确引用的来源编号，
    # 不因同校另有一份同名网页，就给本项目增补分数或截止日。
    references = defaultdict(set)
    for project in read(folder / "projects.json"):
        pid = project["project_id"]
        if pid not in ids:
            continue
        for cycle in project["admission_cycles"]:
            if cycle["cycle_id"] != "27fall" or cycle["status"] != "current":
                continue
            requirements = cycle["requirements"]
            for part in [cycle, requirements, *cycle["timelines"], *requirements.values()]:
                if isinstance(part, dict) and part.get("source_id"):
                    references[part["source_id"]].add(pid)
            if cycle.get("material_source_id"):
                references[cycle["material_source_id"]].add(pid)
    for manifest in sorted((folder / "raw").glob("*evidence.json")):
        record = read(manifest)
        if record.get("cycle_id") != "27fall":
            continue
        if record["university_id"] != folder.name:
            raise ValueError(f"证据不属于所在院校：{manifest}")
        relevant = ids.intersection(record["project_ids"])
        for page in record["pages"]:
            if not page.get("markers"):
                continue
            sid = page["source_id"]
            bound = relevant.intersection(page.get("project_ids", relevant)) | references[sid]
            if not bound:
                continue
            source = sources[sid]
            path = manifest.parent / "27fall" / (sid + archive_suffix(page))
            # 请求不带片段；同一校方目录内，各专业来源仍须逐个匹配完整锚点。
            if (not path.is_file() or urldefrag(source["url"]).url != urldefrag(page["url"]).url
                    or source["content_hash"] != page["content_hash"]):
                raise ValueError(f"归档与来源不符：{path}")
            record_source = dict(source, sitemap=page.get("sitemap", False),
                                 studyprogrammes=page.get("studyprogrammes", False))
            for pid in bound:
                result[pid].append((record_source, is_pdf(page), path))
    return result


def location(url, pages, catalog, count):
    """按页面实际内容类型分层；同网址可以对应多条旧 ID，不能当作独立专业数。"""
    for source, pdf, path in pages:
        if source["url"] != url or source.get("sitemap") or source.get("studyprogrammes"):
            continue
        if path.name.endswith(".docx.gz"):
            return "官方文件 DOCX", source["title"], source["url"], path
        kind = "官方简章 PDF" if pdf else "共用官方网页" if count > 1 else "官方网页"
        return kind, source["title"], source["url"], path
    for source, pdf, path in pages:
        if path.name.endswith(".docx.gz"):
            continue  # 不把 DOCX 正文中的网址当作目录直链。
        if source["url"] == catalog and url in links(path, catalog, pdf, source.get("sitemap", False),
                                                    source.get("studyprogrammes", False)):
            return "目录直链，详情待核", source["title"], catalog, path
    raise ValueError(f"正式入口既无同址归档也无目录直链：{url}")


def join(fields):
    return " ｜ ".join(dict.fromkeys(str(field) for field in fields if field))


def basis(url, source):
    """区分同址原件、目录指向和政府登记，避免将资格登记页当成本届招生页。"""
    if not url:
        return ""
    if url != source:
        return "官方目录直链"
    if url in RECOGNITION_LISTS:
        return "法定资历认可"
    parsed = urlsplit(url)
    host = parsed.netloc
    if host in ACCREDITORS:
        return "法定专业认证"
    # 官方课程目录可核对授位与入学层次。韩、印平台还托管招生文件，不能按整站归类。
    if (host in {"search.studyaustralia.gov.au", "discoveruni.gov.uk"}
            or (host == "www.studyinkorea.go.kr" and parsed.path == "/ko/search/universityInfo.do")
            or (host == "static.tn-mbamca.com" and parsed.path.startswith("/docs/TNMBAMCA-ENGINEERING-COLLEGES-BOOKLET-"))):
        return "政府课程目录"
    return "政府学位登记" if host in REGISTRIES else "院校或招生平台原件"


def deadline_sources(events):
    """和导出逻辑一致：窗口只认区间的终点，不把开放日或补件日列作截止依据。"""
    for event in events:
        name, kind = event["event"].lower(), event["dateType"]
        deadline = name in ("application_deadline", "deadline") and kind in ("exact", "range")
        window = name in ("application_window", "application_period", "window") and kind == "range"
        if (deadline or window) and event["verificationStatus"] != "rejected":
            yield event.get("sourceUrl")


def requirement_scope(old, info):
    """只沿用核对过的条件层级；学校通则不会因专业页存在而升级为专业要求。"""
    if not info["要求来源"]:
        return ""
    scope = old.get("要求适用层级") or "待核范围"
    if scope not in SCOPES:
        raise ValueError(f"未知要求层级：{scope}")
    # 用完整映射表刷新时，条件或出处改变须重新判定层级。仅有人工列的种子用于首次登记。
    fields = ("要求来源", "学术背景", "GPA", "IELTS", "TOEFL", "其他语言", "GRE", "GMAT", "条件与例外")
    if any(k in old and old[k] != safe(str(info[k] or "")) for k in fields):
        return "待核范围"
    return scope


def admissions(project):
    """直接读取公开数据的投递日，不把其他时间线事件、备注或语言占位当作补齐。"""
    req = project["requirements"]
    dates = project["deadlines"]
    values = {k for k, v in req.items() if v}
    fields = {"language" if k in ("ielts", "toefl") else "academic" if k == "gpa" else k for k in values}
    by_field = project.get("requirementSourceUrls", {})
    sources = join(by_field.get(k) or project.get("requirementSourceUrl") for k in sorted(fields))
    refs = join(deadline_sources(project["timeline"]))
    if (dates and not refs) or (values and not sources):
        raise ValueError(f"缺少投递或要求依据：{project['id']}")
    deadlines = join(" · ".join(filter(None, (
        d["date"] + (" 前" if d.get("beforeDate") else ""),
        round_label(d),
    ))) for d in dates)
    return {
        "补录结果": RESULT[bool(values), bool(dates)], "精确投递日与适用人群": deadlines,
        "学术背景": req.get("academic"), "GPA": req.get("gpa"), "IELTS": req.get("ielts"),
        "TOEFL": req.get("toefl"), "其他语言": req.get("language"), "GRE": req.get("gre"),
        "GMAT": req.get("gmat"), "条件与例外": project.get("requirementNotes"),
        "要求来源": sources, "精确日期来源": refs if dates else "",
        "材料清单": join(project["materials"]), "材料来源": project.get("materialSourceUrl") if project["materials"] else "",
    }


def refresh(seed):
    programs = index(read(DATA / "programs.json"), "id")
    schools = read(DATA / "universities.json")
    aliases = read(DATA / "university_aliases.json")["canonicalById"]
    grouped = defaultdict(set)
    totals = Counter()
    for pid, old in seed.items():
        p = programs[pid]
        uid = old["原院校ID"]
        if uid != p["universityId"] or p["cycleId"] != "27fall" or safe(p["program"]) != old["原项目"]:
            raise ValueError(f"院校、项目名称或学期变更，须人工核对：{pid}")
        if p["sourceUrl"] not in (old["原校址"], schools[uid]["website"]):
            totals[urldefrag(p["sourceUrl"]).url] += 1
            grouped[uid].add(pid)
    pages = {}
    for uid, ids in grouped.items():
        pages.update(evidence(ROOT / uid, ids))
    for pid, old in seed.items():
        p = programs[pid]
        uid = p["universityId"]
        school = schools[aliases[uid]]
        candidate = old["待核候选"]
        catalog = old["目录或查找入口"]
        url = title = src = archive = ""
        if pid in grouped[uid]:
            url = p["sourceUrl"]
            kind, title, src, path = location(url, pages.get(pid, []), catalog, totals[urldefrag(url).url])
            archive = path.relative_to(ROOT.parents[1]).as_posix()
        elif old["招生限制"] == "院校身份冲突":
            kind = "院校身份冲突"
        elif candidate:
            kind = "候选待核"
        else:
            kind = "仅查找入口" if catalog else "待定位"
        info = admissions(p)
        paths = {source["url"]: path.relative_to(ROOT.parents[1]).as_posix()
                 for source, _, path in pages.get(pid, [])}
        refs = [url for field in ("要求来源", "精确日期来源", "材料来源")
                for url in (info[field] or "").split(" ｜ ") if url]
        if set(refs) - paths.keys():
            raise ValueError(f"{pid} 缺少申请原件：{set(refs) - paths.keys()}")
        yield {
            "映射状态": kind, "学校": school["name"]["en"], "项目": p["program"], "地区": school["country"],
            "招生限制": old["招生限制"], "入口依据": basis(url, src),
            "官方项目或学位入口": url, "目录或查找入口": catalog,
            "待核候选": candidate, "核对说明": old["核对说明"], **info,
            "存证标题": title, "入口证据网址": src, "原件路径": archive,
            "申请原件路径": join(paths[url] for url in refs),
            "规范院校ID": aliases[uid], **{key: old.get(key, "") for key in SEED},
            "要求适用层级": requirement_scope(old, info),
        }


def safe(value):
    return "'" + value if value and value.lstrip().startswith(("=", "+", "-", "@")) else value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=Path, default=OUTPUT, help="含冻结 ID 与核对信息的映射表")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    with args.seed.open(encoding="utf-8-sig", newline="") as file:
        seed = index(csv.DictReader(file), "项目ID")
    if len(seed) != 5034:
        raise ValueError(f"原始队列必须保留 5034 个 ID，当前为 {len(seed)}")
    rows = sorted(refresh(seed), key=lambda r: (r["学校"], r["项目"], r["项目ID"]))
    temp = args.output.with_suffix(".csv.tmp")
    with temp.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: safe(value) for key, value in row.items()})
    temp.replace(args.output)
    for field in ("映射状态", "补录结果"):
        print(f"[{now()}] {field}：{dict(Counter(row[field] for row in rows))}")


if __name__ == "__main__":
    main()
