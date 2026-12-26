"""PR 门禁回归：旧问题不误拦，新问题不能被旧错误总数掩盖。"""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from tools import check_schemas
from tools.test_txt_to_package import SAMPLE, parse_txt_from_text
from tools.txt_to_package import build_package


@unittest.skipUnless(find_spec("jsonschema"), "独立 Schema 门禁需要 jsonschema")
class SchemaGateTests(unittest.TestCase):
    def test_package_deltas(self):
        validators = check_schemas._validators()
        package = build_package(parse_txt_from_text(SAMPLE), "example.txt")
        university = package["manifest"]["university_id"]
        prefix = f"raw/universities/{university}/"
        baseline = {prefix + name + ".json": json.dumps(package[name]) for name in validators}
        for name, validator in validators.items():
            self.assertFalse(check_schemas._errors(validator, json.dumps(package[name])))
        # 旧包缺 notes 时，审核已有分数不应被误报为整个 requirements 对象的新错误。
        legacy = deepcopy(package["projects"])
        requirements = legacy[0]["admission_cycles"][0]["requirements"]
        requirements.pop("notes")
        previous = check_schemas._errors(validators["projects"], json.dumps(legacy))
        requirements["language"]["verification_status"] = "verified"
        assert previous
        self.assertEqual(previous, check_schemas._errors(validators["projects"], json.dumps(legacy)))
        # 旧项目没有官方 URL；同一错误可以保留，但不能挪到新实体。
        old = deepcopy(package["projects"])
        old[0].pop("official_url")
        baseline[prefix + "projects.json"] = json.dumps(old)

        def git(command, *args):
            if command == "rev-parse":
                return "base"
            if command in ("ls-tree", "diff"):
                return "\0".join(baseline)
            if command == "ls-files":
                return ""
            return baseline[args[0].split(":", 1)[1]]

        with tempfile.TemporaryDirectory() as tmp, patch.object(check_schemas, "ROOT", Path(tmp)), \
                patch.object(check_schemas, "_git", git), patch.object(check_schemas, "_validators", return_value=validators), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            directory = Path(tmp) / prefix
            directory.mkdir(parents=True)
            for path, value in baseline.items():
                (Path(tmp) / path).write_text(value, encoding="utf-8")
            old[0]["name"] = "新名称"
            projects_path = directory / "projects.json"
            projects_path.write_text(json.dumps(old), encoding="utf-8")
            self.assertEqual(check_schemas.check("base"), 0)
            old[0]["project_id"] = "new_project"
            projects_path.write_text(json.dumps(old), encoding="utf-8")
            self.assertEqual(check_schemas.check("base"), 1)
            projects_path.write_text(json.dumps(package["projects"]), encoding="utf-8")
            (directory / "reviews.json").unlink()
            self.assertEqual(check_schemas.check("base"), 1)


if __name__ == "__main__":
    unittest.main()
