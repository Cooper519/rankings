"""比较变更院校包与指定 Git 基线的结构错误；完整语义检查由 data_pipeline 负责。"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACKAGES = "raw/universities"
DOCUMENTS = ("manifest", "projects", "sources", "reviews")


def _git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode("utf-8")


def _validators():
    # Schema 校验独立于日常纯标准库构建，不向本地浏览和抓取引入依赖。
    from jsonschema import Draft202012Validator, FormatChecker

    validators = {}
    for name in DOCUMENTS:
        schema = json.loads((ROOT / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        validators[name] = Draft202012Validator(schema, format_checker=FormatChecker())
    return validators


def _location(document, path):
    """用实体 ID 锚定旧错误；数组重排不改变归属，新实体不能抵消删掉的旧错误。"""
    parts = []
    current = document
    for key in path:
        current = current[key]
        label = key
        if isinstance(key, int) and isinstance(current, dict):
            for field in ("review_id", "project_id", "cycle_id", "timeline_id", "fee_id", "source_id"):
                if current.get(field):
                    label = f"{field}={current[field]}"
                    break
        parts.append(str(label))
    return "/".join(parts) or "/"


def _errors(validator, content):
    if content is None:
        return Counter({("/", "missing", "文件缺失"): 1})
    try:
        document = json.loads(content)
    except ValueError as exc:
        return Counter({("/", "json", str(exc)): 1})
    return Counter(
        (_location(document, error.absolute_path), error.validator, error.message)
        for error in validator.iter_errors(document)
    )


def check(base: str) -> int:
    """读取基线对象，不切换工作区；未跟踪的新包与已删除的文件同样检查。"""
    validators = _validators()
    commit = _git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").strip()
    old_paths = set(_git("ls-tree", "-r", "-z", "--name-only", commit, "--", PACKAGES).split("\0"))
    paths = _git("diff", "--no-renames", "--name-only", "-z", commit, "--", PACKAGES)
    paths += _git("ls-files", "--others", "--exclude-standard", "-z", "--", PACKAGES)
    changed = {p.split("/")[2] for p in paths.split("\0") if p.count("/") == 3
               and p.split("/")[-1] in {f"{name}.json" for name in DOCUMENTS}}
    count = 0
    for university in sorted(changed):
        prefix = f"{PACKAGES}/{university}/"
        existed = any(prefix + name + ".json" in old_paths for name in DOCUMENTS)
        for name, validator in validators.items():
            relative = prefix + name + ".json"
            path = ROOT / relative
            previous = _git("show", f"{commit}:{relative}") if relative in old_paths else None
            current = path.read_text(encoding="utf-8") if path.is_file() else None
            if existed and previous == current:
                continue
            errors = _errors(validator, current)
            if existed:
                errors -= _errors(validator, previous)
            for (where, rule, message), times in errors.items():
                if count < 25:
                    print(f"{relative} {where} [{rule}] {message[:240]}", file=sys.stderr)
                count += times
    print(f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] Schema：检查 {len(changed)} 个变更包，新增错误 {count} 项")
    return int(count > 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="PR 基线提交；本地未提交的修改可用 HEAD")
    args = parser.parse_args()
    return check(args.base)


if __name__ == "__main__":
    sys.exit(main())
