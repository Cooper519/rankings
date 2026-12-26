"""从规范原始包读取待审事实；人工确认或切换已录入周期时默认只预览。"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from tools.data_pipeline import ROOT, REQUIREMENT_FIELDS, _atomic_json, _generated_id, _http_url
from tools.program_scope import exclusion_reason


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _targets(project, cycle):
    """一个选择器只代表一个可审核对象，避免一次操作批准整个学校或学年。"""
    pid, cid = project["project_id"], cycle["cycle_id"]
    yield "project", pid, project, "verification_status", None
    yield "cycle", f"{pid}/{cid}", cycle, "verification_status", "source_id"
    if cycle.get("materials"):
        yield "materials", f"{pid}/{cid}", cycle, "material_verification_status", "material_source_id"
    requirements = cycle.get("requirements")
    if requirements:
        yield "requirements", f"{pid}/{cid}", requirements, "verification_status", "source_id"
        for field in REQUIREMENT_FIELDS:
            row = requirements.get(field, {})
            if "verification_status" in row or "source_id" in row:
                yield f"requirements.{field}", f"{pid}/{cid}", row, "verification_status", "source_id"
    for kind, key in (("timeline", "timelines"), ("fee", "fees")):
        for index, item in enumerate(cycle.get(key, [])):
            record = item.get(f"{kind}_id")
            if not record:
                parts = [pid, cid, index]
                if kind == "timeline":
                    parts.append(item.get("event"))
                record = _generated_id(kind, *parts)
            yield kind, f"{pid}/{cid}/{record}", item, "verification_status", "source_id"


def _packages(root, university):
    for folder in sorted((root / "raw" / "universities").iterdir()):
        if folder.is_dir() and (not university or folder.name == university) and (folder / "projects.json").is_file():
            yield folder


def _missing_fact(kind, item):
    """没有具体内容的记录只能先补证，不能直接将占位值批准为真。"""
    if kind == "timeline":
        return item.get("date_type") in (None, "unknown")
    if kind == "fee":
        return item.get("amount") in (None, "unknown")
    if kind.startswith("requirements."):
        return item.get("status") in (None, "unknown")
    if kind == "requirements":
        return all(item.get(k, {}).get("status") in (None, "unknown") for k in REQUIREMENT_FIELDS)
    return False


def pending(root, args):
    """按学校、项目、周期、事实类型筛选，返回能直接用于 verify 的参数和证据链接。"""
    for folder in _packages(root, args.university):
        sources_path = folder / "sources.json"
        sources = {row["source_id"]: row["url"] for row in _read(sources_path)} if sources_path.is_file() else {}
        for project in _read(folder / "projects.json"):
            if (project.get("status") != "active" or exclusion_reason(project["name"], project.get("official_url") or "")
                    or (args.project and project["project_id"] != args.project)):
                continue
            for cycle in project["admission_cycles"]:
                if cycle["status"] != "current" or (args.cycle and cycle["cycle_id"] != args.cycle):
                    continue
                for kind, key, item, status, source in _targets(project, cycle):
                    if (args.kind and kind != args.kind) or item.get(status) == "verified":
                        continue
                    missing = _missing_fact(kind, item)
                    if missing and not args.include_gaps:
                        continue
                    ref = item.get(source)
                    if not ref and kind == "project":
                        ref = next((k for k, url in sources.items() if url == project.get("official_url")), None)
                    row = {
                        "university": folder.name, "project": project["project_id"], "cycle": cycle["cycle_id"],
                        "kind": kind, "status": item.get(status, "needs_review"),
                        "source": ref, "url": sources.get(ref) or project.get("official_url"), "needsEvidence": missing,
                    }
                    if kind in ("timeline", "fee"):
                        row["record"] = key.split("/")[-1]
                    if kind == "materials":
                        row["value"] = cycle["materials"]
                    elif kind not in ("project", "cycle"):
                        row["value"] = item
                    yield row


def _verify(project, cycle, sources, reviews, args, stamp):
    """只核验维护者明确选择的事实；来源冲突必须显式记录舍弃项。"""
    if not args.reviewer.strip() or not args.decision.strip():
        raise ValueError("请填写审核人及其核验依据")
    if not args.source or args.source not in sources or not _http_url(sources[args.source].get("url")):
        raise ValueError("所选来源必须是该校已记录的有效官方链接")
    if sources[args.source].get("verification_status") in ("rejected", "blocked", "stale"):
        raise ValueError("该来源不可用，请先核查并更新来源")
    if args.source in args.reject or len(set(args.reject)) != len(args.reject) or not set(args.reject) <= sources.keys():
        raise ValueError("舍弃来源必须存在、唯一且与所选来源不同")
    matches = [target for target in _targets(project, cycle)
               if target[0] == args.kind and (not args.record or target[1].split("/")[-1] == args.record)]
    if len(matches) != 1 or (args.kind in ("timeline", "fee") and not args.record):
        raise ValueError("未找到唯一目标，时间或费用需指定唯一 --record；原始 ID 冲突应先人工拆分")
    kind, key, item, status, source = matches[0]
    if _missing_fact(kind, item):
        raise ValueError("尚无可核验内容，请先补充官方依据和事实")
    if source:
        previous = item.get(source)
        if previous and previous != args.source and previous not in args.reject:
            raise ValueError("切换证据时须用 --reject 明确记录原来源")
        item[source] = args.source
    if kind in ("timeline", "fee"):
        item[f"{kind}_id"] = args.record
    item[status] = "verified"
    review = {
        "review_id": "review_" + stamp.strftime("%Y%m%d_%H%M%S_%f"),
        "entity_type": kind.split(".")[0], "entity_id": key,
        "field_name": kind.split(".")[-1] if "." in kind else status,
        "selected_source_id": args.source, "rejected_source_ids": args.reject,
        "reviewed_by": args.reviewer.strip(), "decision": args.decision.strip(), "reviewed_at": stamp.isoformat(),
    }
    reviews.append(review)
    return review


def change(root, args):
    """仅处理一个院校中的一个项目。预览与应用走相同的选择和验证路径。"""
    folder = next(_packages(root, args.university), None)
    if folder is None:
        raise ValueError("未找到指定院校包")
    projects = _read(folder / "projects.json")
    manifest = _read(folder / "manifest.json")
    selected = [p for p in projects if p["project_id"] == args.project]
    if len(selected) != 1:
        raise ValueError("未找到唯一项目")
    project = selected[0]
    if exclusion_reason(project["name"], project.get("official_url") or ""):
        raise ValueError("该记录属于非硕士项目或信息页；若名称有误，请先依据官方来源修正")
    cycles = project["admission_cycles"]
    selected = [c for c in cycles if c["cycle_id"] == args.cycle]
    if len(selected) != 1:
        raise ValueError("未找到唯一周期，请先录入该周期的官方资料")
    cycle = selected[0]
    stamp = datetime.now(timezone.utc)
    modified = {}
    if args.action == "activate":
        preview = {"previous": [c["cycle_id"] for c in cycles if c["status"] == "current"], "current": args.cycle}
        for row in cycles:
            row["status"] = "current" if row is cycle else "historical"
    else:
        reviews_path = folder / "reviews.json"
        reviews = _read(reviews_path) if reviews_path.is_file() else []
        sources = {s["source_id"]: s for s in _read(folder / "sources.json")}
        preview = _verify(project, cycle, sources, reviews, args, stamp)
        modified[reviews_path] = reviews
    if args.apply:
        manifest["updated_at"] = stamp.date().isoformat()
        modified[folder / "projects.json"] = projects
        modified[folder / "manifest.json"] = manifest
        # 审核证据先于状态写入；若某个文件落盘失败，恢复本次已写入的文件。
        originals = {p: p.read_bytes() if p.exists() else None for p in modified}
        written = []
        try:
            for path, document in modified.items():
                _atomic_json(path, document, pretty=True)
                written.append(path)
        except OSError:
            for path in reversed(written):
                if originals[path] is None:
                    path.unlink()
                else:
                    path.write_bytes(originals[path])
            raise
    return {"applied": args.apply, "project": args.project, "change": preview}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("list", "verify", "activate"):
        cmd = commands.add_parser(name)
        for field in ("university", "project", "cycle"):
            cmd.add_argument("--" + field, required=name != "list")
        if name != "activate":
            cmd.add_argument("--kind", required=name == "verify")
        if name == "list":
            cmd.add_argument("--limit", default=20, type=int)
            cmd.add_argument("--include-gaps", action="store_true", help="同时列出仍需补证的占位记录")
        else:
            cmd.add_argument("--apply", action="store_true", help="确认后写入原始包；默认只预览")
        if name == "verify":
            cmd.add_argument("--record")
            cmd.add_argument("--source", required=True)
            cmd.add_argument("--reject", action="append", default=[])
            cmd.add_argument("--reviewer", required=True)
            cmd.add_argument("--decision", required=True)
    args = parser.parse_args(argv)
    print(f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] 核验队列：{args.action}", file=sys.stderr)
    try:
        if args.action == "list":
            if args.limit < 1:
                raise ValueError("--limit 必须大于零")
            for index, row in enumerate(pending(args.root, args), 1):
                print(json.dumps(row, ensure_ascii=False))
                if index >= args.limit:
                    break
        else:
            print(json.dumps(change(args.root, args), ensure_ascii=False))
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
