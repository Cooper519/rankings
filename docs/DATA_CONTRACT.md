# RankingSelect 项目架构与数据约定

原始包版本：1（向后兼容扩展）；SQLite 与导出版本：3。
各项目独立指定当前申请周期，公开周期集合见 `data-manifest.json` 的 `quality.currentCycles`。

## 1. 目标与边界

RankingSelect 是静态优先的个人申请信息站。仓库是数据和版本的唯一来源：

- GitHub Pages 或任意静态 Server 只负责展示生成后的 JSON。
- 本地维护工具负责读取原始包、校验、构建 SQLite 和导出静态 JSON。
- 贡献通过 GitHub Pull Request 完成，不提供在线编辑。
- 原始数据和来源证据必须长期可追溯。
- 前端只显示 current admission cycle；历史周期继续保留。

## 2. 数据流

    院校 TXT / 手工 JSON / 抓取输出       榜单 adapter
                    │                         │
                    └──────── raw/ ───────────┘
                              │
                        Schema 与语义校验
                              │
                   normalized/rankingselect.sqlite
                              │
                         generated/*.json
                              │
                       React 静态前端构建
                              │
                    GitHub Pages / 静态 Server

原始包和转换脚本是主要维护对象。SQLite 与 generated JSON 是可重建、可提交的构建产物，不能作为唯一数据源。

## 3. 目录约定

    raw/
    ├── universities/<university_id>/
    │   ├── manifest.json
    │   ├── projects.json
    │   ├── sources.json
    │   ├── reviews.json
    │   ├── raw/
    │   └── notes.md
    └── rankings/<source>/
        ├── manifest.json             # 有原始采集信息时记录 capturedAt
        ├── response-<timestamp>.*    # 原始响应也可保存在批次子目录
        └── normalized.json

    normalized/
    └── rankingselect.sqlite

    generated/
    ├── universities.json
    ├── programs.json
    ├── projects.json
    ├── admission_cycles.json
    ├── timelines.json
    ├── requirements.json
    ├── fees.json
    ├── sources.json
    ├── data-manifest.json
    └── rankings/<source>.json

    schemas/
    ├── manifest.schema.json
    ├── projects.schema.json
    ├── reviews.schema.json
    └── sources.schema.json

旧版抓取证据位于 scraper/raw，不等同于新的 raw/universities 契约。

## 4. 标识符

所有 ID 都是稳定标识符：

- 只使用小写 ASCII 字母、数字、下划线和短横线。
- ID 发布后不能回收或复用。
- 名称变化不自动改变 ID。
- 实体废弃时使用 inactive 或 archived，不物理删除。

项目 ID：

    project_id = university_id + campus_id + normalized_program_code

例如：

    u_tu_delft_main_cs_msc

同名项目只有在校区、实际学位项目或申请身份发生变化时才拆成不同 project。学年差异通过 admission cycle 表达。

## 5. 原始包文件

manifest.json 描述学校和包版本。projects.json 保存一个数组，每个 project 嵌套多个 admission cycle。sources.json 保存项目包引用的全部来源。reviews.json 保存冲突来源的人工选择。

JSON Schema 是结构级契约：

- schemas/manifest.schema.json
- schemas/projects.schema.json
- schemas/reviews.schema.json
- schemas/sources.schema.json

跨文件引用仍需语义校验，例如 project.university_id 必须等于 manifest.university_id，所有 source_id 必须存在于 sources.json。

## 6. Admission cycle

周期以入学学年为主：

    {
      "cycle_id": "27fall",
      "academic_year": 2027,
      "entry_term": "fall",
      "status": "current"
    }

规则：

- 同一项目可以保留多个周期。
- 网站只展示 active 项目中唯一的 current 周期。没有 current 时不展示，多于一个时严格构建失败；普通构建隔离该项目，避免混用两个学年的要求。
- 旧周期改为 historical，不删除。
- timeline、requirements 和 fees 都属于周期。
- 一个项目的不同周期可以有不同学费和要求。

### 公开硕士项目范围

`tools/program_scope.py` 用同一组规则控制公开项目和待审核事实。明确标为本科、博士、非硕士专业学位或
独立证书、文凭的条目记为 `excluded_non_master`；明确的申请指南、目录、奖助学金和账号服务等页面
记为 `excluded_information_page`。不按标题长度或单独的 MFA、目录后缀、招生 URL 推断；
名称同时指明硕士阶段的本硕或硕博联读保留。信息不足的候选仍需人工核验。

隔离只影响公开项目、待审队列、提醒和覆盖统计，不能当作完成了数据补录。原始包、主库和关系导出
仍保留相关项目及其周期、事件和来源。可在 `generated/validation_issues.json` 按上述代码和项目 ID 查明原因，
在 `quality.excludedPrograms` 和 `quality.excludedByReason` 查看隔离数量。误收项目应从官方页面重新核对；
误判时纠正原始名称或细化规则并重建，不通过修改核验状态绕过范围判断。

已录入下一周期后，用以下命令预览该项目的切换；核对后在命令末尾加 `--apply`。
命令不会复制旧日期或费用，不创建尚无官方记录的周期。切换后原周期及其审核记录保留在原始包、主库和关系导出中。

    python -m tools.review_queue activate --university u_example --project u_example_main_cs --cycle 28fall

### 材料清单

在 TXT 的 `[cycle 项目ID 周期ID]` 中用分号列出材料；JSON 使用同名字符串数组。
清单非空时，`material_source_id` 必须指向本校的正式来源。无证据时留空，空数组表示尚无可用清单。

    materials = CV; 成绩单; 推荐信
    material_source_id = src_admissions
    material_verification_status = needs_review

主库在 `admission_cycles` 保存顺序、来源和审核状态。前端对应
`materials`、`materialSourceUrl` 和 `materialVerificationStatus`。

## 7. Timeline

每条 timeline 包含：

- timeline_id
- event
- date_type
- date / date_end
- applicant_group
- round
- source_id
- verification_status

日期类型：

- exact：精确日期 YYYY-MM-DD。
- month：精确到月份 YYYY-MM。
- range：date 与 date_end 都是 YYYY-MM-DD。
- rolling：学校明确表示滚动申请。
- tba：学校明确表示待公布。
- unknown：已检查但无法确认。

rolling、tba 和 unknown 不能附带虚构日期。

若官网明确要求在所列日期**之前**提交，TXT 和 JSON 使用 `before_date = true`（JSON 用布尔值），仅限 exact 或 range 的截止边界。SQLite 原样存储日期和标志，前端导出 `beforeDate: true`。例如 5 月 1 日前提交，仍记为 5 月 1 日；从该日开始不再显示为尚未截止。未声明此条件的旧记录沿用原日期语义。

每个当前项目的 `timeline` 保留所有事件、`dateType`、起止日期、轮次、群组、核验状态和可追踪的来源 URL。
只有 `application_deadline` / `deadline` 的精确日期、区间终点和明确申请窗口的区间终点进入
`deadlines`。补件期限、月份、滚动申请和待公布时间不参与倒计时。开窗事件单列为 `applicationWindows`。
官网明确允许迟交的常规提交期限单列为 `on_time_deadline`，在 `round` 说明适用范围和迟交条件，不作为最终截止或提醒。
申请人群组缺失时显示 Unknown，只有明确适用于所有人时才显示 All。国际生与本地学生分别为
International、Domestic，不能用欧盟身份替代；时间和费用的 `rawApplicantGroup` 保留细分条件。

## 8. Requirements

第一版只结构化：

- language：考试名称与最低分。
- gre：required、optional、not_required 或 unknown，以及可选最低分。
- gmat：同 GRE。
- academic：状态和成绩/背景文字说明。
- notes：无法可靠归类的补充内容。

考试分数用字符串保存。字段缺失不能解释为“无要求”。

四组要求可以分别声明 `source_id` 与 `verification_status`。前端
`requirementStatus` 区分 required、optional、not_required 和 unknown；
`requirementSourceUrl` 是公共来源，`requirementSourceUrls` 按字段给出其他来源。
评分与描述沿用 `requirements`。具体要求按该兼容字段是否有内容统计，包括语言分数、GRE/GMAT
必需或可选说明、学术要求原文；只有语言 required 而未给出考试分数，不计入该项。

## 9. Fees

第一版只允许：

- tuition
- registration

amount 只能是 unknown 或非负数字字符串。其他信息通过 currency、period、applicant_group 和 condition 表达。费用属于 admission cycle。

## 10. 来源、证据与人工选择

来源类型：

- official_web
- official_api
- official_pdf
- manual_entry
- archive

数据校验状态：

- discovered
- extracted
- needs_review
- verified
- stale
- rejected

verified 只能由人工审核产生。多个来源冲突时保留全部证据，记录人工选择、舍弃来源、决策理由、审核人和时间；不能静默覆盖。

项目和周期亦可设置 `verification_status`，未声明时按待核验处理。前端 `verified` 汇总项目、
当前周期、要求及显式记录的子项、时间事件、费用和非空材料清单；只有全部已核验才为真。
`deadlineReviewed` 单独反映可参与倒计时的日期，不代表整个项目已核验。

### 校级申请说明

学校公布的通则可在 `sources.json` 的对应来源上添加 `admission_guide`，包含 `cycle_id` 和非空的 `summary`。摘要须说明适用人群、学院或路径。只接受有 HTTPS 网址、`evidence_text` 和 `content_hash` 的官方网页、PDF 或 API。

主库按院校和来源保存说明；导出时只接受 `extracted`、`needs_review`、`verified`，且规范院校在该周期仍有公开项目。院校视图 `admissionGuides` 包含周期、摘要、原文链接、采集时间及审核状态。项目详情只展示同周期说明，不自动填入专业条件、材料、倒计时或费用。

### 人工核验

先从候选清单取得学校、项目、周期、记录 ID 和来源。加 `--include-gaps` 可同时查看需先补证的占位记录。
对照官方页面确认适用学年、轮次和申请群组，再填写审核依据。

    python -m tools.review_queue list --kind timeline --limit 20
    python -m tools.review_queue verify --university u_example --project u_example_main_cs --cycle 27fall --kind timeline --record deadline_1 --source src_admissions --reviewer 王明 --decision "已核对该学年非欧盟首轮截止日"

第二条默认预览，核对无误后加 `--apply`。如需改选证据，用 `--reject 原来源ID` 记录原来源；
先更新原始事实，再核验，命令不会根据理由自动改写日期、分数或费用。无确切内容的时间、金额、要求应先补证。
支持 `project`、`cycle`、`timeline`、`fee`、`materials`、`requirements` 和已有独立来源或状态的
`requirements.language` 等四组子项。仅时间和费用需 `--record`。每次操作只确认一个对象，追加记录至
`reviews.json`，不自动批准其他事实。直接更新原始包后不要用旧版 TXT 覆盖审核结果。

## 11. SQLite 规范化模型

主数据库当前使用以下表：

    universities
    university_aliases
    campuses
    projects
    admission_cycles
    timelines
    requirements
    fees
    sources
    admission_guides
    reviews
    ranking_entries
    data_packages
    validation_issues
    schema_metadata

约束：

- 开启 SQLite 外键。
- 不使用级联物理删除。
- 主库和院校包使用 snake_case；既有前端兼容视图使用 camelCase。
- 原始包版本见 manifest 的 `schema_version`，主库版本见 `schema_metadata`，导出版本见 `data-manifest.json` 的 `schemaVersion`。
- Schema 变化必须提供 migration。
- 同一份输入重复构建必须得到相同输出。

**从 SQLite v1 或 v2 迁移**：先保留完整原始包与当前有效快照，执行下方严格重建命令。
v3 主库由原始包重新生成，不对唯一副本直接执行 ALTER。仅有旧主库时须先恢复相应原始包，不能从前端视图反推缺失信息。旧 v2 主库仍可单独执行 `export`，该路径不会生成校级说明。

旧包缺少时间或费用 ID 时，沿用原构建器的稳定 ID。旧时间事件 ID 相同且只有来源不同，保留全部证据并记
`timeline_multiple_sources` 警告；同 ID 内容冲突或完全重复是错误。旧来源的 pending、blocked 保留原值，
不视为已核验。旧费用键 `fee_type` 兼容读取，新包写 `type`。存量空包、缺文件和非规范学校 ID 在报告中列为警告。
普通构建将问题写入 `generated/validation_issues.json`；严格构建发现语义错误时不会替换原主库或导出。

标准命令：

    python -m tools.data_pipeline validate --strict
    python -m tools.data_pipeline all --strict

`dataTimestamp` 取院校包更新时间、来源采集时间、审核时间、榜单实际采集时间中的最大有效值，
不使用榜单年份、构建时钟或例行检查时间。无有效时间时为空。质量报告中的 `currentPrograms`、
`programsWithDeadline`、`programsWithMaterials`、`programsWithFeeAmount`、`programsWithRequirement`、
`programsWithReviewedDeadline` 和 `programsVerified` 按当前公开项目计数；`universitiesWithGuides` 按有校级说明的规范院校计数；
`timelineByDateType` 按当前项目的时间事件计数，`unknownTimelines` 和 `counts` 则包含历史周期。

项目库另按规范院校、`campusId`、周期和项目名折叠相同首页的空目录项。存在唯一有独立申请证据的同名项目时，不重复展示仅有校方首页、条件相同的空占位项。不同校区、具体条件和多份独立申请记录保留；旧项目 ID 仍可从收藏或详情地址查到。该展示数量不替代上述主库统计。

## 12. 榜单 Adapter

QS、THE、ARWU、U.S. News 和 CS Rankings 各自实现 adapter，统一提供：

    fetch()
    parse()
    normalize()
    validate()

每个 adapter 声明 source、endpoint、authentication_mode、adapter_version 和 pagination_strategy。

运行规则：

- adapter 只在本地或 GitHub Actions 中运行。
- 每次请求接口当前最新 edition。
- 原始响应快照不能被覆盖。
- 当前 SQLite 和前端只展示每个榜单的最新有效 edition。
- 请求或校验失败时保留上一份有效快照，并标记 fallback。
- 凭证只存放在环境变量或 GitHub Actions Secrets。

如存在 `raw/rankings/refresh-status.json`，导出时将该文件放到 `data-manifest.json` 的
`rankingRefresh`。候选版本与已发布版本分别记录；刷新检查本身不改变稳定数据时间。

## 13. 学校 URL 派生清单

`school_urls.json` 是静态前端使用的派生索引，不替代院校原始包中的来源证据。每条记录必须包含：

    canonicalId
    name
    country
    url
    urlKind
    verificationStatus
    sourceFile

`urlKind` 区分学校主页、官方项目目录、官方项目入口和官方院系主页，不允许改变字段语义。`verificationStatus` 区分 verified、recorded、blocked 和 review；被身份流程标记为 rejected 的 URL 不得发布。URL 缺失时前端显示“URL 待补”，不能填入搜索页、第三方聚合页或猜测域名。

官方院系 URL 的可信度高于未核验的项目入口。若项目入口域名已被学校主页、官方项目目录或官方院系数据归属于另一个 `canonicalId`，派生时必须移除该项目入口，不能用跨校域名满足 URL 完整率。

## 14. 发布规则

首次运行增量 Schema 校验和招生证据回放时安装依赖。对本地未提交的改动以 HEAD 为基线，PR 改用目标分支的基线提交：

    python -m pip install "jsonschema[format-nongpl]>=4.18,<5" -r scraper/requirements-admissions.txt
    python -m tools.check_schemas --base HEAD

脚本检查新增、修改或删除的四种原始 JSON。新增包必须满足完整结构；旧包按文件、实体、字段和错误内容
逐条扣除基线中已有的问题，不能用修掉一条旧错误抵消另一条新错误。门禁只处理结构，跨文件关联和
全量数据语义仍须执行 `python -m tools.data_pipeline validate --strict`。

Pull Request 必须检查：

- JSON Schema。
- ID 格式、唯一性和跨文件引用。
- admission cycle 和日期类型。
- fee 类型与金额。
- 官方来源 URL。
- 招生简章和网页的归档完整性、可回放字段（`python -m scraper.programs.monitor_admissions`）。
- 可重复构建。
- Python 测试。
- TypeScript 和 Vite 构建。

结构、ID、外键或来源引用错误必须阻止合并。timeline、requirements 或 fee 没有证据时可以构建，但前端必须显示 unknown、tba、needs_review 或 stale，不能显示为“无要求”。

GitHub Pages、根域静态 Server 和本地开发共用相同生成数据契约。部署路径差异只由前端 base/basename 配置处理。
