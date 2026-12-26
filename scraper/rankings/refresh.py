"""检查公开最新榜单并归档候选；仅显式批准指定批次时更新本地正式输入。"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

from ..utils import OPENER, _Resp
from .adapter import ARWU, THE, COUNTRIES
from .csrankings import CSRankings, render_dom
from .qs import QS
from .usnews import USNews


ROOT = Path(__file__).resolve().parents[2] / "raw" / "rankings"
ADAPTERS = {cls.source: cls for cls in (QS, THE, ARWU, USNews, CSRankings)}
LOG = logging.getLogger(__name__)


def _json(document):
    return (json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


class Capture:
    """每次检查独立目录。原始内容先排他写入，再解析；只保存还原响应所需的元数据。"""

    def __init__(self, path):
        self.path = path
        self.requests = []
        path.mkdir(parents=True, exist_ok=False)

    def save(self, url, name, body, status=None, encoding=None):
        with (self.path / name).open("xb") as file:
            file.write(body)
        self.requests.append({"url": url, "file": name, "httpStatus": status,
                              "contentEncoding": encoding, "byteLength": len(body)})

    def get(self, url, name):
        if self.requests:
            time.sleep(1)
        try:
            response = OPENER.open(url, timeout=35)
        except HTTPError as exc:
            response = exc
        except (URLError, OSError) as exc:
            raise RuntimeError(f"读取 {name} 失败（{type(exc).__name__}）") from exc
        with response:
            body = response.read()
            encoding = response.headers.get("Content-Encoding")
            self.save(url, name, body, response.status, encoding)
            if response.status != 200:
                raise ValueError(f"{name} 返回 HTTP {response.status}")
            final = urlsplit(response.url)
            if final.scheme != "https" or final.hostname != urlsplit(url).hostname:
                raise ValueError(f"{name} 跳转至非预期来源")
            return _Resp(body, response.status, {"Content-Encoding": encoding})

    def render(self, url, name):
        body = render_dom(url)
        self.save(url, name, body)
        return body.decode("utf-8")


class Replay:
    """批准和离线复核共用同一解析路径，逐个核对文件、来源和请求顺序，不重发请求。"""

    def __init__(self, path, manifest):
        self.path = path
        self.requests = iter(manifest["requests"])

    def _read(self, url, name, status):
        request = next(self.requests, None)
        if (not request or request["url"] != url or request["file"] != name
                or request["httpStatus"] != status):
            raise ValueError("批次来源、顺序或状态不匹配")
        body = (self.path / name).read_bytes()
        if len(body) != request["byteLength"]:
            raise ValueError("原始依据长度不一致")
        return _Resp(body, status, {"Content-Encoding": request["contentEncoding"]})

    def get(self, url, name):
        return self._read(url, name, 200)

    def render(self, url, name):
        return self._read(url, name, None).text


def _replace(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp") as file:
        file.write(data)
    Path(file.name).replace(path)


def check_source(source: str, root=ROOT) -> dict:
    """即使外部请求失败，也单独记录该榜的检查结果；当前发布数据始终只读。"""
    original = (root / source / "normalized.json").read_bytes()
    active = json.loads(original)
    adapter = ADAPTERS[source](active)
    now = datetime.now(timezone.utc)
    batch = Path("checks") / source / now.strftime("%Y%m%dT%H%M%S%fZ")
    capture = Capture(root / batch)
    url = adapter.endpoint.format(year=adapter.active_year)
    LOG.info("[%s] 检查官方版次：%s", source, url)
    try:
        rows = adapter.normalize(adapter.parse(adapter.fetch(capture)))
        adapter.validate(rows)
        status = "current" if rows == active else "candidate"
        reason = "与已发布快照一致" if status == "current" else "候选有变化，待人工审核"
        if status == "candidate":
            with (capture.path / "previous.json").open("xb") as file:
                file.write(original)
        with (capture.path / "top500.normalized.json").open("xb") as file:
            file.write(_json(rows))
    except Exception as exc:
        status = "fallback"
        reason = f"{type(exc).__name__}: {str(exc)[:160]}"
    result = {
        "status": status, "fallback": status == "fallback", "reason": reason,
        "activeYear": adapter.active_year, "discoveredYear": adapter.year,
        "checkedAt": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "sourceUrl": url, "batchManifest": (batch / "manifest.json").as_posix(),
    }
    manifest = {
        "schemaVersion": 1, "source": source, "adapterVersion": adapter.adapter_version,
        "authenticationMode": adapter.authentication_mode, "paginationStrategy": adapter.pagination_strategy,
        "capturedAt": now.strftime("%Y%m%dT%H%M%SZ"), "requests": capture.requests, **result,
    }
    with (capture.path / "manifest.json").open("xb") as file:
        file.write(_json(manifest))

    path = root / "refresh-status.json"
    report = json.loads(path.read_bytes()) if path.exists() else {"schemaVersion": 1, "sources": {}}
    report["sources"][source] = result
    _replace(path, _json(report))
    LOG.log(logging.WARNING if result["fallback"] else logging.INFO, "[%s] %s：%s · %s",
            source, status, reason, capture.path)
    return result


def replay(source, path):
    """用批次保存的基线复放；不允许修改预览文件后绕过校验。"""
    meta = json.loads((path / "manifest.json").read_bytes())
    adapter = ADAPTERS[source](json.loads((path / "previous.json").read_bytes()))
    if (meta["source"] != source or meta["status"] != "candidate" or meta["fallback"]
            or meta["adapterVersion"] != adapter.adapter_version or meta["activeYear"] != adapter.active_year):
        raise ValueError("候选批次、旧版或解析器版本不符，请重新检查")
    record = Replay(path, meta)
    rows = adapter.normalize(adapter.parse(adapter.fetch(record)))
    adapter.validate(rows)
    if (adapter.year != meta["discoveredYear"] or next(record.requests, None) or rows == adapter.active
            or rows != json.loads((path / "top500.normalized.json").read_bytes())):
        raise ValueError("候选与原始依据复放结果不一致")
    return rows


def _check_identities(root, source, rows):
    """拒绝别名重复、跨榜同 ID 异校等情况；只允许沿用已确认的同校关系。"""
    aliases = root.parent / "university_aliases.json"
    mapping = json.loads(aliases.read_bytes())["canonicalById"]
    identities = {mapping.get(r["universityId"], r["universityId"]) for r in rows}
    if len(identities) != len(rows):
        raise ValueError("同一规范院校在候选中出现多次")
    before = json.loads((root / source / "normalized.json").read_bytes())
    old = {r["universityId"] for r in before}
    added = {r["universityId"]: r for r in rows if r["universityId"] not in old}
    for uid, row in added.items():
        cid = mapping.get(uid, uid)
        path = root.parent / "universities" / cid / "manifest.json"
        if path.is_file():
            school = json.loads(path.read_bytes())
            country = school["country"]
            if ((uid == cid and school["name"] != row["name"]) or
                    COUNTRIES.get(row["country"], row["country"]) != COUNTRIES.get(country, country)):
                raise ValueError(f"新增 ID 与正式院校包冲突：{uid}")
    for path in root.glob("*/normalized.json"):
        for prior in json.loads(path.read_bytes()):
            row = added.get(prior["universityId"])
            if row and (row["name"] != prior["name"] or
                        COUNTRIES.get(row["country"], row["country"]) !=
                        COUNTRIES.get(prior["country"], prior["country"])):
                raise ValueError(f"新增 ID 与其他榜冲突：{row['universityId']}")


def approve(source, stamp, note, root=ROOT):
    """本地人工确认后归档并替换 raw 输入，不构建、提交或推送。"""
    if os.environ.get("GITHUB_ACTIONS") or not re.fullmatch(r"\d{8}T\d{12}Z", stamp) or not note.strip():
        raise ValueError("仅本地允许批准，须指定完整检查批次号及审核说明")
    path = root / "checks" / source / stamp
    published = root / source
    active = published / "normalized.json"
    manifest = published / "manifest.json"
    status = root / "refresh-status.json"
    prior = {p: p.read_bytes() if p.exists() else None for p in (active, manifest, status)}
    report = json.loads(prior[status])
    item = report["sources"][source]
    batch = json.loads((path / "manifest.json").read_bytes())
    if (item["status"] != "candidate" or item["batchManifest"] != f"checks/{source}/{stamp}/manifest.json"
            or any(batch.get(k) != v for k, v in item.items())
            or (path / "previous.json").read_bytes() != prior[active]):
        raise ValueError("非最近候选或正式数据已变化，请重新检查")
    rows = replay(source, path)
    _check_identities(root, source, rows)
    year = rows[0]["year"]
    archive = published / f"year={year}" / f"captured-at={stamp}"
    archive.mkdir(parents=True, exist_ok=False)
    for name in ["previous.json", "manifest.json", "top500.normalized.json",
                 *(r["file"] for r in batch["requests"])]:
        with (archive / name).open("xb") as file:
            file.write((path / name).read_bytes())
    if prior[manifest] is not None:
        (archive / "previous-manifest.json").write_bytes(prior[manifest])
    if replay(source, archive) != rows:
        raise ValueError("归档内容已变化，拒绝写入正式快照")
    official_url = batch["sourceUrl"]
    if source == "arwu":
        official_url = ARWU.endpoint.format(year=year)
    elif source == "qs":
        official_url = batch["requests"][1]["url"]
    new_manifest = {
        "source": source, "year": year, "edition": f"{year}-{year+1}" if source == "usnews" else str(year),
        "recordCount": len(rows), "capturedAt": batch["capturedAt"], "sourceUrl": official_url,
        "batchManifest": (archive / "manifest.json").relative_to(published).as_posix(),
        "approvedAt": datetime.now(timezone.utc).isoformat(), "review": note.strip(),
    }
    item.update(status="current", reason="候选已人工批准", activeYear=year,
                batchManifest=(archive / "manifest.json").relative_to(root).as_posix())
    changed = []
    try:
        for target, data in ((active, rows), (manifest, new_manifest), (status, report)):
            if (target.read_bytes() if target.exists() else None) != prior[target]:
                raise ValueError("审核期间输入发生变化，已停止替换")
            _replace(target, _json(data))
            changed.append(target)
    except Exception:
        for target in reversed(changed):
            if prior[target] is None:
                target.unlink()
            else:
                _replace(target, prior[target])
        raise
    LOG.info("[%s] 已批准本地输入：%s，旧版与原始依据：%s", source, active, archive)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=ADAPTERS, help="仅检查指定榜单；默认检查五榜")
    parser.add_argument("--approve", metavar="批次号", help="仅在本地复核后更新指定榜单的 raw 输入")
    parser.add_argument("--review-note", default="", help="人工核实来源、版次、口径和院校身份的说明")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if args.approve is not None:
        if not args.source or not args.review_note.strip():
            parser.error("批准必须同时指定 --source、--approve 和 --review-note")
        approve(args.source, args.approve, args.review_note)
        return 0
    if args.review_note:
        parser.error("--review-note 仅用于显式批准")
    sources = [args.source] if args.source else ADAPTERS
    results = [check_source(source) for source in sources]
    return int(any(r["fallback"] for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
