# DocFinder V2.0 开发文档（架构 · 计划 · 难点 · 验收）

> 架构总设计：猫猫（2026-11-27）｜执行：外部开发模型｜源码：`F:\Antigravity\Workspace\DocFinder`
> 必读背景：`D:\gpt\deliverables\Codex全局交接-20261126\10-DocFinder项目交接.md`、项目内 `DESIGN.md`（V1.3 接口契约）

---

## 0. 现场状态（开工前必读）

| 项 | 状态 |
|---|---|
| V1.3 原版完整备份 | `F:\Antigravity\Workspace\DocFinder-v1.3-backup`（**禁止修改**，回滚用） |
| `core/models.py` | ✅ 已按 V2 改写（草稿，未测试）：新增 `WORK_EXTENSIONS / is_work_document / WORK_FILETYPES`，分类改为 `word/excel/ppt/pdf/folder/other` |
| `core/ai_client.py` | ✅ 已按 V2 改写（草稿，未测试）：`DoubaoError`、`unwrap_cli_output`、`extract_json_object(raw, expected_keys)`、`salvage_classification`、`save_raw_output`、`-p -` stdin 传参、`-C data/ai_work` |
| 其余文件 | 仍为 V1.3，需按本文改造 |
| 现有单元测试 | 因分类常量变化，`test_core.py` 分类用例会失败，需按 V2 重写 |
| 临时探针目录 | `F:\Antigravity\Workspace\DocFinder-probe`（可删，不进包） |
| 环境 | Win + PowerShell 5.1 + Python 3.10.11；纯标准库 + Tkinter；**不引入第三方依赖** |

---

## 1. 实测 Bug 根因分析与修复方案

### Bug 1：豆包 AI 盘点 0 命中（全部落入「AI未明确归类」）
**已核实的豆包 CLI 真实输出结构**（本机 `doubao model list --output-format json` 实测）：
```text
stdout: {"type":"result","subtype":"success","is_error":false,"result": <字符串 或 对象>}
stderr: [cli-chat] {"level":"info","eventName":"cli_task_started",...}   ← 日志行
```
主人在公司电脑抓到的模型回复片段：内容结构正确（`work_confirmed[{index,suggested_tags,suggested_folder,summary}]`），但**很长且在中途被截断**。

**根因（多重叠加）**：
1. 旧 `extract_json_object` 只在 `result` 为字符串时解包；`result` 为对象/含代码块/多层字符串时失败；
2. 40 个文件一批 + 每项长摘要 + 归档目录 → 输出过长被截断 → `json.loads` 整体失败 → 返回 `{}`；
3. 失败后**静默**把整批放进 `need_review`，没有任何报错与原始输出留存；
4. 用 argv 传含双引号的长 prompt，Node 前端二次解析存在风险（PowerShell 5.1 也会吞内部双引号——本机探针用 PS 直接传参卡死即为佐证）。

**修复（ai_client.py 已有草稿，需完成接入 + 测试）**：
- 统一走 `doubao.exe -C <data/ai_work> --model ... --effort low --output-format json -p -`，**prompt 经 stdin（UTF-8）传入**；
- `unwrap_cli_output`：过滤 `[cli-` 日志行 → 识别 `type=result` 信封 → `is_error` 时抛 `DoubaoError` → `result` 为 str/dict/list 均能取文本；兼容 stream-json 逐行；
- `extract_json_object(raw, expected_keys)`：支持代码块、前后解释文字、多层 JSON 字符串、按期望键挑选最相关对象；
- `salvage_classification`：截断时用 `raw_decode` 逐条抢救已完整的 `{"index":..}` 条目并按所在分区归类；
- 解析彻底失败 → `save_raw_output()` 落盘 `data/logs/parse_fail_raw_*.txt`，抛出带「回复开头预览 + 日志路径」的 `DoubaoError`，UI 必须弹窗展示，**禁止静默**；
- 盘点批次改为 **15 个/批**，输出字段精简为 `index / suggested_tags(≤3) / summary(≤20字)`，去掉 `suggested_folder`；`index` 兼容字符串数字；`ignored` 兼容整数或对象。
- **必须用真机豆包跑一次**（本机已登录）确认 `-p -` stdin 方式返回正常、耗时可接受；如 `-p -` 不可用，回退为 argv 但必须用 `subprocess` 列表传参（不经 PowerShell/cmd）。

### Bug 2：手动打标签不生效、不回显
**根因**：
1. `db.batch_update_tags` → `_merge_and_write` 中 **ADS 写入失败时直接跳过 SQLite 写入**（V1.3 测试 `test_unavailable_stream_falls_back...` 甚至把这一错误行为固化了）。公司电脑桌面常被重定向到 OneDrive / 网络共享 / 非 NTFS 卷，或文件被 Office 占用 → ADS 写失败 → 标签既没进库也没报错；弹窗仍显示「已追加（影响 0 项）」并 0.5s 自动关闭，用户误以为成功；
2. 打标弹窗只展示全局「常用标签」，**从未读取并展示所选文件自身已有的标签**；
3. 资源管理器右键打标在独立进程中写库，主界面仅靠 `<FocusIn>` 刷新，不可靠。

**修复**：
- **SQLite 为唯一真相源，ADS 为尽力而为的「随文件迁移」副本**：先合并元数据（ADS 读取 → 回退 DB 记录）→ **无论 ADS 成败都写 SQLite** → 返回 `{updated, ads_failed:[paths]}`；
- 弹窗新增「当前已有标签」区：单选显示该文件全部手动标签（可点 × 移除）+ AI 标签（只读灰色）；多选显示并集及「n/总数」计数；
- 弹窗结果文案区分：「已保存 N 项」/「其中 M 项文件不支持隐形标签，仅保存在数据库」；保存后不自动秒关（或至少 1.5s 且显示结果）；
- 主界面增加**跨进程变更检测**：每 1.5s 轮询 `PRAGMA data_version`（只读、极轻），变化即刷新列表与看板；
- 核对所有入口的 `db_path` 均为 `<程序目录>\data\docfinder.db`（`main.py`、`tray_app`、`tag_dialog`、右键 `Tag-Files.bat`）。

### Bug 3：Tooltip 只有空框没有字
**根因**：`hover_tooltip.py` 中 `Label` 先于 `Canvas` 创建，二者同为 `tip` 的子控件；`canvas.create_window(window=label)` 时 Label 在堆叠顺序上**位于 Canvas 之下被遮挡**，只看到画出的圆角底框。
**修复**：放弃 Canvas 圆角方案，改为 `Toplevel(overrideredirect) → Frame(bg=边框色, padx=1, pady=1) → Label(bg=#FFF7D8, fg=#3B2F12)`，显式设置 fg/bg、`wraplength=300`、字体微软雅黑 9；去掉 `-transparentcolor`；保留 300ms 延时、离开/点击/销毁隐藏、屏幕边缘翻转定位。

### Bug 4：范围爆炸
- 删除全盘扫描入口：`full_scan.fixed_drive_roots` 及 UI 中「扫描全盘」按钮全部移除；
- 所有自动扫描/建库只遍历**用户指定工作区**，且只认 `.doc .docx .ppt .pptx .pdf .xls .xlsx`（`models.is_work_document`，排除 `~$` 临时文件、隐藏文件、排除目录）；
- 默认工作区 = **真实桌面路径**（用 `SHGetFolderPathW(CSIDL_DESKTOPDIRECTORY=0x10)` 获取，兼容 OneDrive/域重定向，失败回退 `~\Desktop`）；
- **旧库迁移**：DB `PRAGMA user_version` < 2 时：重算 `category`；删除「非工作文档 且 无手动标签 且 无摘要」的垃圾行（只删索引行，绝不碰原文件/ADS），然后置 `user_version=2`。

---

## 2. V2.0 总体架构

```mermaid
flowchart TD
    subgraph UI["ui/ 纯 Tkinter"]
        TA["tray_app.py 主界面+托盘"]
        OB["onboarding.py 4步新手引导"]
        LD["library_dialog.py 资料库管理(新)"]
        TD["tag_dialog.py 打标弹窗"]
        HT["hover_tooltip.py"]
        WT["win_tray.py 原生托盘"]
    end
    subgraph CORE["core/ 纯标准库"]
        LIB["library.py 扫描/去重/入库/AI打标(新)"]
        AI["ai_client.py 豆包CLI封装"]
        CLS["full_scan.py 仅保留AI盘点分类"]
        DB["db.py SQLite WAL + FTS5"]
        ADS["ads_meta.py NTFS ADS"]
        SC["scanner.py 同步(移动/删除)"]
        EX["extractor.py 正文提取"]
        CFG["config.py"]
    end
    OB --> LD
    TA --> LD
    TA --> LIB
    LD --> LIB
    LIB --> CLS --> AI
    LIB --> EX
    LIB --> DB
    LIB --> ADS
    TD --> DB
    SC --> DB
```

### 2.1 目录结构变化
```text
core/library.py          新增：工作区扫描、严格去重、三种入库、AI 打标签流水线
ui/library_dialog.py     新增：资料库管理弹窗（替代 scan_review_dialog.py，可在其基础上改）
ui/scan_review_dialog.py 删除或并入 library_dialog
core/full_scan.py        只保留 classify_candidates_with_ai（AI 盘点），删除全盘逻辑
data/logs/               豆包原始输出/错误日志（运行时生成，不进包）
data/ai_work/            豆包 -C 空工作目录（运行时生成，不进包）
```

### 2.2 核心接口契约（新增/变更）

**`core/models.py`**（已完成）
- `WORK_EXTENSIONS`、`is_work_document(path)`、`classify_path(path,is_dir)->word|excel|ppt|pdf|folder|other`、`WORK_FILETYPES`（文件选择框过滤器）

**`core/config.py`**
- `default_config()`：`watch_dirs=[真实桌面]`，新增 `close_to_tray: True`、`config_version: 2`；删除 Documents 默认项
- `desktop_dir()`：SHGetFolderPathW 实现

**`core/db.py`**
- `batch_update_tags(paths, add, remove) -> dict(updated:int, ads_failed:list[str])`（**ADS 失败也写库**；不存在的路径跳过）
- `get_tags_for(paths) -> dict[path, {"manual":[...], "ai":[...]}]`（弹窗回显用）
- `indexed_keys() -> set[str]`（`path_key` 集合，去重用）
- `pending_ai_paths(limit=None) -> list[str]`：`summary=''` 且 `ai_tags='[]'` 的工作文档
- `update_ai_meta(path, summary, ai_tags, doc_date, doc_type, entities)`：**保留 manual_tags**
- `data_version() -> int`（`PRAGMA data_version`）
- `search(..., category)` 支持新分类；迁移逻辑见 1-Bug4

**`core/library.py`**（新）
- `iter_work_documents(roots, cancelled=None)`：只产出工作文档（复用 scanner 的排除目录/重解析点规则）
- `scan_new_documents(db, roots, cancelled=None) -> (new:list[dict], skipped_existing:int)`：**按 `path_key` 严格去重**，已入库一律不返回
- `import_documents(db, items, cancelled=None, on_progress=None) -> dict(added, skipped, failed:list[str])`：再次校验去重（并发/重复点击安全）；存在 ADS 元数据则带入；若 item 带 AI 建议标签/摘要则写入 `ai_tags/summary`
- `ai_tag_documents(db, paths, doubao_exe, force=False, cancelled=None, on_item=None) -> dict(done, failed:list[(path,err)])`：逐个 `extract_text` → `summarize_document` → `update_ai_meta` + ADS 尽力写；`force=False` 时跳过已有 AI 摘要/标签者；每完成一个回调 `on_item(path, meta|None, error|None)`

**`core/full_scan.py`**
- `classify_candidates_with_ai(candidates, doubao_exe, batch_size=15, cancelled, on_batch) -> dict(work_confirmed, need_review, ignored, errors:list[str])`：单批解析失败 → 该批进 `need_review`，reason=「AI 返回无法解析，见日志 xxx」，并记入 `errors`；**全部批次失败则抛 `DoubaoError`**

---

## 3. 产品流程设计

### 3.1 新手引导（`ui/onboarding.py` 重写为分页向导，线性 4 步，上一步/下一步）

| 步 | 内容 | 完成条件 |
|---|---|---|
| 1 豆包 CLI | 「一键查找」→ 未找到显示「一键下载安装」（npm `@bytedance/doubao-cli`，无 npm 则打开官网）→「一键登录」（`login --qr=png` 自动打开二维码 PNG）→ 用 `auth status` 显示登录状态 | 可「跳过（不用 AI 功能）」 |
| 2 托盘与右键 | 勾选「点 X 最小化到托盘」（写 `close_to_tray`）；说明左键托盘=搜索、右键=打开主界面/退出；「一键注册右键菜单」/「卸载」 | 任意 |
| 3 工作区 | Listbox 显示目录，默认真实桌面；「添加目录」「移除所选」；提示「仅扫描 Word/PPT/PDF/Excel」；实时显示预估文档数（后台线程计数） | 至少 1 个目录 |
| 4 首次入库 | 三选一单选：A 全量入库 / B AI 盘点入库 / C 手动选择入库 →「开始建库」 | 建库完成即写 `onboarding_done=True` 并关闭向导 |

第 4 步「开始建库」：保存配置 → 打开 `LibraryDialog(roots=工作区, mode=A/B/C, autostart=True, from_onboarding=True)`；A 模式自动扫描并直接入库后弹结果；B 自动扫描+AI 盘点，用户确认后入库；C 列出全部未入库文档（默认不勾选）+「添加其他文件…」。**不再有 V1.3 第 3 步与主界面 AI 盘点的重复逻辑**。

### 3.2 资料库管理弹窗（`ui/library_dialog.py`）
- 顶部：目录列表（默认读 `watch_dirs`，可增删，可勾选「保存为默认工作区」）+ 入库方式 A/B/C 单选 +「扫描新文档」
- 扫描结果条：「发现 X 个未入库文档，已跳过 Y 个已入库文档」
- 列表：☑ / 文件名 / 类型 / AI 建议（B 模式）/ 路径；分页 300 行；全选/取消全选/仅看 AI 判定为工作文档
- 底部：进度条 + 取消 +「确认入库所选」；完成后回调主界面刷新
- 严格去重：扫描阶段 + 入库阶段双重校验 `path_key`

### 3.3 主界面（`ui/tray_app.py`）
- 顶部按钮：`AI 打标签` `重新阅读并打标签` `资料库管理` `同步` `新手向导` `设置`（删除「AI 盘点」）
- **AI 打标签**：取 `pending_ai_paths()`，0 个则提示「所有文档都已有 AI 摘要」；后台线程逐个处理，每完成一个即更新对应行的「标签/摘要/状态」列与看板计数；按钮运行中变为「停止 AI 打标签」；失败项汇总弹窗（含错误与日志路径）
- **重新阅读并打标签**：对列表多选行 `force=True` 执行，未选中则提示
- 状态列：`🤖 已总结` / `🏷️ 已打标` / `📄 仅索引` / `⏳ AI 阅读中` / `❌ AI 失败`
- 分类筛选：全部 / Word / Excel / PPT / PDF / 其他
- 同步：遍历工作区（不弹选择框，用 `watch_dirs`），只更新已入库文件的移动/删除；结束提示「另发现 N 个未入库新文档，可在资料库管理入库」
- 保留：建库状态看板、Tooltip 大白话说明（每个按钮都要有）、子弹窗单实例 `refocus`、子弹窗 `transient + 临时 topmost` 防遮挡
- 新增应用级单实例：本地端口 `127.0.0.1:48922`，二次启动只发送「show」后退出
- `data_version` 轮询 1.5s 自动刷新（右键打标后主界面立即回显）

---

## 4. 开发计划（按顺序，上游验收后再做下游）

| 阶段 | 内容 | 产出 |
|---|---|---|
| P1 核心层 | 完成 `models/config/db(迁移+新接口)/ads_meta/library/full_scan/scanner`，`ai_client` 接入 | core 全部可单测 |
| P2 豆包实测 | 用本机已登录豆包跑：单文档 `summarize_document`、15 个文件名的 `classify_candidates_with_ai`，记录真实 stdout 样本存入 `tests/fixtures/doubao_*.txt` | 真实样本 + 解析通过 |
| P3 单元测试 | 重写/新增测试（见 §6），全绿 | `python -m unittest discover -s tests -v` |
| P4 UI | tooltip → tag_dialog → library_dialog → onboarding → tray_app | GUI 可用 |
| P5 实测 | 按 §6.2 清单逐项实测并截图 | 截图 + 结论 |
| P6 打包交付 | 更新 README/DESIGN，打包 zip，更新交接文档 | `DocFinder-v2.0.zip` |

---

## 5. 关键难点与规避要点

1. **豆包输出不稳定**：永远按「信封解包 → 期望键挑选 → 截断抢救 → 失败落盘+报错」四层处理；不得再出现静默回退。
2. **Tk 线程安全**：所有 AI/扫描/入库在 `threading.Thread` 中执行，结果经 `queue` + `after()` 回主线程；工作线程禁止直接操作控件。
3. **SQLite 并发**：主界面、右键打标进程、后台线程共用 WAL；单连接内用现有 `RLock`；跨进程靠 `BEGIN IMMEDIATE` + `timeout=10`（`sqlite3.connect(..., timeout=10)`）。
4. **ADS 不可用场景**（OneDrive/网络盘/FAT/文件被占用）：只影响「随文件迁移」，不影响打标与搜索；UI 用文案告知，不弹错误吓人。
5. **低内存**：列表渲染上限 300 行；扫描用生成器；正文提取 `max_chars=3500`；不常驻大对象。
6. **豆包调用耗时**（单次约数十秒～2 分钟）：一律后台执行、可取消（批次/文件之间检查取消标志）、超时 180s；进度实时显示。
7. **Windows 脚本规范**：`.bat` 用 GBK+CRLF 或纯 ASCII+CRLF；`.ps1` 含中文用 UTF-8 BOM+CRLF；按 PowerShell 5.1 语法。
8. **安全边界**：豆包登录必须由主人扫码；测试中禁止注册/卸载真实右键菜单以外的系统改动；不改系统代理；不删除任何用户原文件。

---

## 6. 验收规范

### 6.1 单元测试（必须全部通过，数量 ≥ 25）
- **ai_client**：①`{"type":"result","result":"<含```json代码块的字符串>"}` ②`result` 为对象 ③多层 JSON 字符串 ④混入 `[cli-chat]` 日志行 ⑤`is_error=true` 抛 `DoubaoError` ⑥截断输出（用主人提供的公司电脑片段构造）`salvage_classification` 至少抢救出完整条目 ⑦完全无法解析 → 抛错且 `data/logs` 生成日志 ⑧真实样本 fixture 解析
- **full_scan**：批次 15；`index` 字符串数字兼容；单批失败进 `errors` 不影响其他批；全部失败抛错
- **library**：只扫 7 种后缀（放入 .txt/.png/.exe/~$x.docx 验证被排除）；排除目录；`scan_new_documents` 去重（已入库不返回）；`import_documents` 重复调用第二次 added=0；AI 打标签 pending 逻辑与 `force` 逻辑；`update_ai_meta` 不覆盖手动标签
- **db**：ADS 写失败（mock `open` 拒绝 `:docfinder_meta`）时**仍写入 SQLite**并在 `ads_failed` 中返回；`get_tags_for` 回显；`data_version` 在另一连接写入后变化；V1.3 旧库迁移（构造 `.txt` 无标签行被清理、有手动标签的行保留、category 重算）
- **config**：默认工作区仅桌面
- **tooltip**：创建 Tk 根窗口，触发 `_show()` 后断言 Label 的 `cget("text")` 非空、`fg != bg`，且 Label 是可见顶层子控件（`winfo_ismapped`）

### 6.2 实机交互验收（逐项截图存 `F:\Antigravity\Workspace\DocFinder-v2-acceptance\`）
| # | 场景 | 通过标准 |
|---|---|---|
| 1 | 首次启动新手引导 | 4 步线性、无重复；第 3 步默认显示真实桌面路径 |
| 2 | 方式 A 全量入库 | 只入库 7 类文档；结果数 = 工作区内文档数 |
| 3 | 再次全量入库同目录 | 新增 0，提示已跳过 N |
| 4 | 方式 B AI 盘点（真实豆包） | 命中数 > 0；人为制造解析失败时弹出含日志路径的错误 |
| 5 | 方式 C 手动选择 | 仅入库勾选/添加的文件 |
| 6 | 主界面右键「编辑标签」追加 | 关闭弹窗后「标签」列立即显示 `#新标签` |
| 7 | 再次打开同文件的打标弹窗 | 「当前已有标签」显示上次标签，可 × 移除 |
| 8 | 资源管理器右键打标（独立进程） | 主界面 ≤2s 自动刷新显示 |
| 9 | Tooltip | 悬停任一按钮，气泡文字清晰可读（截图） |
| 10 | AI 打标签 | 只处理无 AI 摘要的文档；逐行实时更新摘要/标签/状态 |
| 11 | 勾选→重新阅读并打标签 | 已有摘要的文档被重写，手动标签保留 |
| 12 | 托盘 | 点 X 隐藏到托盘；左键托盘弹出并聚焦搜索框；右键菜单 打开主界面/退出 |
| 13 | 单实例 | 子弹窗重复点击只前置不重复开；二次启动程序只唤起已有窗口 |
| 14 | 内存 | 空闲时 pythonw 工作集 < 60 MB（任务管理器截图） |

### 6.3 交付物
- `F:\Antigravity\Workspace\DocFinder-v2.0.zip`：绿色免安装，**不含** `data/*.db*`、`data/config.json`、`data/logs`、`data/ai_work`、`__pycache__`、`prompts/`、测试截图；包含 `Start-DocFinder.bat`、`Tag-Files.bat`、`scripts/`、`core/`、`ui/`、`tests/`、`main.py`、`README.md`（UTF-8，写清 V2 用法）、`DESIGN.md`（更新为 V2 契约）
- 交付汇报必须区分「已实测通过 / 仅静态检查 / 未验证或受阻」
- 更新 `D:\gpt\deliverables\Codex全局交接-20261126\10-DocFinder项目交接.md` 与 `00-先读我.md` 对应条目
