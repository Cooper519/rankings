"""执行离线回归：兼容历史 main 入口，并纳入标准 unittest。"""
from __future__ import annotations

import importlib
import sys
import traceback
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    passed, failed = [], []
    for folder in ("tools", "scraper", "scraper/programs", "scraper/rankings"):
        for path in sorted((ROOT / folder).glob("test_*.py")):
            rel = path.relative_to(ROOT)
            try:
                mod = importlib.import_module(".".join(rel.with_suffix("").parts))
                suite = unittest.defaultTestLoader.loadTestsFromModule(mod)
                if suite.countTestCases():
                    if not unittest.TextTestRunner().run(suite).wasSuccessful():
                        failed.append(rel)
                        continue
                elif hasattr(mod, "main"):
                    mod.main()
                else:
                    continue
                passed.append(rel)
            except Exception:
                traceback.print_exc()
                failed.append(rel)
    print(f"[{datetime.now().astimezone().isoformat(timespec='seconds')}] 回归模块：{len(passed)} 通过，{len(failed)} 失败")
    for name in failed:
        print(f"失败：{name}")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
