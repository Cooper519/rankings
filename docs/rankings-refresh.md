# 检查五榜更新

从仓库根目录执行；使用 Python 3.11 以上版本。除 CSRankings 需要本地 Chromium 外，检查仅使用标准库。没有浏览器时，其他四榜仍可独立检查。

```bash
python -m scraper.rankings.refresh
python -m scraper.rankings.refresh --source the
python -m unittest scraper.rankings.test_refresh -v
```

原有 `python scraper/main.py` 和 `cd scraper` 后的 `python main.py --source qs` 也进入预览。它们不再直接改前端 JSON、不再加载旧种子项目。旧版 THE、ARWU 单次抓取函数仍可复现其指定历史版次，不用于发现最新版。

## 先看检查结果

`raw/rankings/refresh-status.json` 按榜单保留最近一次检查。单榜运行不清空其他榜的检查时间。每次检查只写这个状态文件和独立的 `raw/rankings/checks/<source>/<批次号>/`，不覆盖任何历史响应。检查目录默认不提交；其中 `manifest.json` 记录 UTC 时间、请求 URL、字节数及传输编码。响应按原始字节保存，有压缩时按清单解压；CS 保存公开渲染后的 DOM。

- `current`：前 500 条与正式快照一致，或候选已人工批准。
- `candidate`：有效结果发生变化，`top500.normalized.json` 等待审核；对照 `previous.json` 查看具体变化。
- `fallback`：获取、解析、身份或完整性检查失败。原版仍生效，原因见 `reason`，命令继续检查其他榜并最终返回 1。不可把上版当作刚抓到的最新版。

GitHub Actions 的“五榜公开来源检查”允许手动触发，每周一 UTC 02:17 自动执行。作业只有仓库读取权限，失败仍上传 `rankings-preview`（保留 14 天），不更新分支或网站。要批准时在本地重新检查，以当前工作区的检查批次为准。

## 各榜核对口径

| 榜单 | 如何识别版次与记录 |
| --- | --- |
| QS | 在 [QS 站点地图](https://www.qs.com/sitemap.xml) 选最新版世界大学排名 Excel 页面；只读页面公开指向的官方工作簿，核对标题、年度和列名。站点受限时不改用旧版归档。 |
| THE | 从 [官方最新页](https://www.timeshighereducation.com/world-university-rankings/latest/world-ranking) 读取表格版次、类别及标题，保留前 500 行，并列和区间不重排。 |
| ARWU | 从现有版本的[官方榜单页](https://www.shanghairanking.com/rankings/arwu/2026)年份选择框取最大已列版次，请求该版综合榜接口。 |
| U.S. News | [官方页面](https://www.usnews.com/education/best-global-universities/rankings) 的前 50 页逐页核对跨年版本、页码、总数、每页 10 条、唯一院校 ID 和综合排名字段。年份取起始年。 |
| CSRankings | [官方全球 AI 五领域](https://csrankings.org/#/index?ai&vision&mlmining&nlp&inforet&world)（AI、视觉、机器学习、自然语言处理、Web 与信息检索），读取网站默认起止年、全球范围、原始名次与并列，年份表示统计区间末年。使用 `CSRHRS_PATH` 指定 Chromium 可执行文件，或使用已安装的 Chrome。 |

旧 CS 快照缺少原始渲染结果和采集清单，只有榜单年份及院系元数据。旧脚本按地区合并并重新连续编号，与快照中的并列名次不同。不能据此断定前后两版的统计范围一致，更不能把同年分数差直接解释为排名趋势。

## 人工审核后才更新本地 raw

先检查批次中来源网址、年份、统计范围、新增和移除的院校，以及同校更名、合并、国家和别名关系。名称与国家相同才沿用旧 ID；新名称只生成候选 ID。遇到更名或合并不能确定时先停止，补充可追溯的身份规则并重新检查。不要编辑候选文件绕过复放。

```bash
# 将批次号和说明换成实际审核结果；示例不会自动取最近批次。
python -m scraper.rankings.refresh --source the --approve "批次号" --review-note "实际审核结论与来源"
```

只允许本地批准该榜最近的 `candidate`。命令复放已保存的原始请求，核对版本、500 条记录、未变动的正式基线、同榜重复别名与新增 ID 的跨榜冲突。任何不符均停止。通过后会把批次、旧快照及原有清单存入 `raw/rankings/<source>/year=<年>/captured-at=<批次号>/`，更新该榜的 `normalized.json`、`manifest.json` 和检查状态。原始响应不覆盖。不能与另一轮抓取、批准或构建同时进行。

批准只更改本地输入。按仓库规范运行 `python -m tools.data_pipeline all --strict`、`python run_all_tests.py` 和 `npm --prefix frontend run build`，再审核差异。若批准后需恢复，使用归档中的 `previous.json` 和原有 `previous-manifest.json` 还原该榜；旧版没有清单时也要撤回新增的正式清单。重新检查、重建并核对后再提交；命令不会提交或发布。
