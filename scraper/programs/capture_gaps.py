"""从已登记的官方入口补采 27fall 候选。抓取、项目匹配与事实入库分开。"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit

import requests
from lxml import html

from tools.program_scope import CONFLICTING_HOMEPAGES
from .monitor_admissions import digest, now
from .scope_policy import is_mainland_china_country

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "frontend/public/data"
# 登记网址与院校身份冲突，明确指定名单也不能据此认定官方域名。
CONFLICTING_SCHOOLS = set(CONFLICTING_HOMEPAGES)
ADMISSION = re.compile(r"entry requirements|admission requirements|english (?:language|proficiency)|"
                       r"application (?:process|requirements|materials|checklist|deadlines?)|"
                       r"how to apply|supporting documents|apply for (?:a )?(?:master|graduate)", re.I)
CATALOG = re.compile(r"\b(?:postgraduate|graduate|master['’]?s?)\b.{0,24}"
                     r"(program|course|stud|admission|appl|taught|degree|catalog)|"
                     r"^(?:postgraduate|graduate|master['’]?s?|graduate school|postgraduate taught|"
                     r"find a course|study|academics|admissions?|études|formation|studium)$", re.I)
EXCLUDE = re.compile(r"undergraduate|bachelor|ph\.?d\b|doctoral|login|sign in|events?|news|"
                     r"privacy|cookie|mailto:|alumni|campus tour|webinar|scholarship", re.I)
DEGREE = re.compile(r"\b(?:msc|m sc|ma|ms|meng|llm|master(?: of (?:science|arts) in)?|mba|med|mph)\b")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def subject(value):
    """仅用于发现链接；同名不等于同学位，不能据此发布申请条件。"""
    text = value.casefold().replace("&", " and ").replace("(catalog listing)", "")
    return " ".join(DEGREE.sub(" ", re.sub(r"[^\w ]", " ", text)).split())


def targets():
    """按规范院校汇总真实入口，保留原始项目 ID；不从域名拼接项目地址。"""
    aliases = read(DATA / "university_aliases.json")["canonicalById"]
    schools = read(DATA / "universities.json")
    groups = defaultdict(list)
    for p in read(DATA / "programs.json"):
        uid = p["universityId"]
        if p["cycleId"] == "27fall" and not is_mainland_china_country(schools[uid]["country"]):
            groups[aliases.get(uid, uid)].append(p)
    links = defaultdict(list)
    for row in read(DATA / "feature2_coverage.json")["schools"]:
        links[aliases.get(row["canonicalId"], row["canonicalId"])].extend(row["urls"])
    for file in sorted((ROOT / "scraper/playwright").glob("catalog_overrides_priority_*.json")):
        for row in read(file):
            uid = row["universityId"]
            links[aliases.get(uid, uid)].extend([row.get("indexUrl"), *row.get("catalogPages", [])])
    for key, programs in sorted(groups.items()):
        if key in CONFLICTING_SCHOOLS:
            continue
        home = [schools[p["universityId"]]["website"] for p in programs]
        domains = {urlsplit(url).netloc.lower().removeprefix("www.") for url in home if url}
        sites = [*home, *(p["sourceUrl"] for p in programs), *links[key]]
        yield key, domains, programs, list(dict.fromkeys(s for s in sites if s))


def official(url, domains) -> bool:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    host = parsed.netloc.lower()
    return (parsed.scheme == "https" and re.fullmatch(r"[a-z0-9.-]+", host) is not None
            and any(host == d or host.endswith("." + d) for d in domains if d))


def get(session, url, domains):
    """每次重定向都校验归属；拒绝访问时不换身份、不反复请求。"""
    for _ in range(6):
        if not official(url, domains):
            raise ValueError("非校内 HTTPS 跳转")
        with session.get(url, allow_redirects=False, timeout=(5, 12), stream=True) as r:
            if r.is_redirect:
                url = urljoin(url, r.headers["Location"])
                continue
            meta = dict(url=r.url, http_status=r.status_code, content_type=r.headers.get("Content-Type", ""))
            if r.status_code != 200 or "html" not in meta["content_type"].lower():
                return {**meta, "status": "blocked" if r.status_code in (401, 403, 429) else "unavailable"}, None
            data = bytearray()
            for chunk in r.iter_content(65536):
                data.extend(chunk)
                if len(data) > 4_000_000:
                    raise ValueError("页面超过 4 MB")
            return {**meta, "status": "captured", "content_hash": digest(data)}, bytes(data)
    raise ValueError("重定向过多")


def parse_page(data, content_type):
    """优先使用响应头或页面声明的编码；没有声明时按 UTF-8 解析。"""
    if not data:
        raise ValueError("网页响应为空")
    charset = re.search(r"""charset\s*=\s*["']?([^\s;"']+)""", content_type, re.I)
    if charset:
        return html.fromstring(data, parser=html.HTMLParser(encoding=charset[1]))
    if re.search(br"<meta\b[^>]*\bcharset\s*=", data, re.I):
        return html.fromstring(data)
    return html.fromstring(data, parser=html.HTMLParser(encoding="utf-8"))


def discover(tree, url, domains, subjects):
    for a in tree.xpath("//a[@href]"):
        title = " ".join(a.text_content().split())
        if not title or len(title) > 155 or EXCLUDE.search(title):
            continue
        dest = urldefrag(urljoin(url, a.get("href"))).url
        if not official(dest, domains) or re.search(r"\.(?:pdf|docx?|xlsx?|zip)(?:\?|$)", dest, re.I):
            continue
        if subject(title) in subjects:
            yield 0, dest
        elif ADMISSION.search(title):
            yield 1, dest
        elif CATALOG.search(title):
            yield 2, dest


def capture(job, out, limit):
    key, domains, programs, sites = job
    folder = out / key
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "pages.jsonl"
    records = [json.loads(row) for row in log.read_text("utf-8").splitlines()] if log.exists() else []
    cache = {row["requested_url"]: row for row in records}
    subjects = {subject(p["program"]) for p in programs} - {""}
    queue = [(0, 0, s.replace("http://", "https://", 1)) for s in sites]
    seen, blocked = set(), set()
    discovered = 0
    with requests.Session() as session, log.open("a", encoding="utf-8") as f:
        session.headers["User-Agent"] = "RankingSelect/1.0 (public graduate admissions research)"
        while queue:
            queue.sort()
            rank, depth, url = queue.pop(0)
            url = urldefrag(url).url
            if url in seen or not official(url, domains):
                continue
            host = urlsplit(url).netloc
            if depth and (discovered >= limit and rank or depth > 4):
                continue
            seen.add(url)
            if depth:
                discovered += 1
            try:
                if url in cache:
                    meta = cache[url]
                    if meta["status"] != "captured":
                        if meta["status"] == "blocked":
                            blocked.add(host)
                        continue
                    data = gzip.decompress((folder / meta["file"]).read_bytes())
                    tree = parse_page(data, meta.get("content_type", ""))
                else:
                    if host in blocked:
                        continue
                    if records:
                        time.sleep(1.2)
                    meta = {}
                    try:
                        meta, data = get(session, url, domains)
                        if meta["status"] == "captured":
                            # 解析成功再创建独占归档，失败也占一条日志，便于断点续抓。
                            tree = parse_page(data, meta.get("content_type", ""))
                            meta["title"] = " ".join(tree.xpath("string(//title)").split())[:250]
                    except (requests.RequestException, ValueError, LookupError, html.etree.LxmlError) as exc:
                        meta.update(status="error", error=str(exc)[:300])
                        data = None
                    if meta["status"] == "blocked":
                        blocked.add(host)
                    meta.update(requested_url=url, retrieved_at=now(), depth=depth)
                    if data:
                        meta["file"] = f"page-{len(records):05}.html.gz"
                        with (folder / meta["file"]).open("xb") as archive:
                            archive.write(gzip.compress(data, compresslevel=3, mtime=0))
                    records.append(meta)
                    print(json.dumps(meta, ensure_ascii=False), file=f, flush=True)
                if data:
                    seen.add(meta["url"])
                    queue.extend((n + 1 if n else 0, depth + 1, dest)
                                 for n, dest in discover(tree, meta["url"], domains, subjects) if dest not in seen)
            except (ValueError, LookupError, html.etree.LxmlError) as exc:
                print(f"[{now()}] {key} 解析失败：{exc}", flush=True)
    print(f"[{now()}] {key} {len(programs)} 条：{dict(Counter(r['status'] for r in records))}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--schools", type=Path, help="每行一个规范 ID；不传则覆盖项目库全部院校")
    parser.add_argument("--limit", type=int, default=22, help="每校探索页上限，已知入口及同名项目不占此限")
    parser.add_argument("--workers", type=int, default=10)
    args = parser.parse_args()
    allowed = set(args.schools.read_text("utf-8-sig").split()) if args.schools else None
    jobs = [job for job in targets() if allowed is None or job[0] in allowed]
    jobs.sort(key=lambda job: -len(job[3]))
    print(f"[{now()}] 开始补抓 {len(jobs)} 所学校", flush=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(lambda job: capture(job, args.output, args.limit), jobs))


if __name__ == "__main__":
    main()
