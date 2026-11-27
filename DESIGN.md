# DocFinder V2.7 接口契约

架构、产品流程和验收标准见 [DESIGN-V2.0.md](DESIGN-V2.0.md)。运行环境为 Windows、Python 3.10 标准库、Tkinter 和 ctypes。豆包工作 CLI 由用户安装并登录。

## 启动与配置

- `main.py` 无参数时启动搜索窗口和托盘。窗口进程监听 `127.0.0.1:48922`，收到 `show\n` 后确认 `ok\n` 并调度 Tk 唤起窗口。再次启动只发送唤起请求。右键 `--tag <paths...>` 保持单独的短时多选聚合流程，`--sync <dirs...>` 与兼容别名 `--scan` 执行目录同步。
- 主窗口和打标入口共用程序目录下的 `data/docfinder.db`。配置文件为 `data/config.json`。
- `ai_consent_granted` 控制盘点、粗读、精读和 AI 搜索。新配置默认关闭，旧配置缺少该字段时保持兼容。图形入口禁用相应按钮，任务在首次启动 CLI 和 stdin 回退前重新检查授权。
- `core.quota.QuotaTracker` 将每次任务的 CLI 调用次数、文件数、输入字符数以及可确认的额度变化写入 `data/ai_stats.json`。统计只记录数值和任务类型、完成时间。
- `core.config.desktop_dir()` 使用 `SHGetFolderPathW(0x10)` 请求真实桌面路径，失败时回退到 `~/Desktop`。`default_config()` 默认 `watch_dirs=[desktop_dir()]`、`close_to_tray=True`、`config_version=2`。
- `core.models` 提供 `WORK_EXTENSIONS`、`WORK_FILETYPES`、`is_work_document(path)` 和 `classify_path(path, is_dir=False)`。文档后缀为 `.doc .docx .xls .xlsx .ppt .pptx .pdf`。索引分类为 `word | excel | ppt | pdf | folder | other`。主窗口筛选为全部、Word、Excel、PPT、PDF、其他。

## 核心模块

### SQLite 与元数据

`core.db.DocFinderDB(db_path)` 使用 WAL、FTS5、10 秒连接超时和进程内锁。`user_version < 2` 时重算分类，移除无手动标签且无摘要的非工作索引行，并完成旧版分类迁移。版本低于 3 时新增 `ai_level`，已有摘要或 AI 标签的记录标为 `coarse`，其余标为 `none`。V4 扩展 `read_failed` 状态，保持已有 AI 层级、主键及 FTS 索引。

- `search(query="", category="all", date_from="", date_to="", limit=200, *, ai_level=None, pending_only=False)` 按空格分词并要求每个词均命中索引文本，支持类型、日期、AI 层级和手动标签过滤。`get_item(path)` 返回索引记录或 `None`。
- `batch_update_tags(paths, add_tags, remove_tags=None)` 返回 `{updated, ads_failed}`。已入库项以 SQLite 元数据为准，首次入库可读取原有 ADS。路径不存在时跳过，ADS 写入失败时仍保存 SQLite。
- `get_tags_for(paths)` 返回路径到 `{manual, ai}` 的映射。`get_all_tags(limit=50)` 返回按频次排序的标签。`data_version()` 返回当前连接的 `PRAGMA data_version`，供主窗口检查跨连接更新。
- `indexed_keys()` 返回标准化绝对路径键。`pending_ai_paths(limit=None)` 返回 AI 层级为 `none` 的工作文档。`update_ai_meta(path, summary, ai_tags, doc_date, doc_type, entities, ai_level="fine")` 更新 AI 字段和层级、保留手动标签，返回 `ItemMeta` 并尽力同步 ADS。
- `update_manual_summary(path, summary)` 更新单个索引项摘要和 ADS 副本，保留标签及 AI 层级。
- `core.ads_meta.read_meta(path)` 和 `write_meta(path, meta)` 读写 NTFS `:docfinder_meta` 流。目录还支持隐藏的 `.docfinder_meta.json`。ADS 是可移植副本。

### 工作区、入库与 AI

- `core.library.iter_work_documents(roots, cancelled=None)` 遍历指定工作区。自动发现会跳过隐藏文件、Office 临时文件、排除目录和重解析点。
- `scan_new_documents(db, roots, cancelled=None)` 返回 `(new, skipped_existing)`。候选记录包含 `path, name, size, mtime, category`，重叠目录按 `path_key` 去重。
- `import_documents(db, items, cancelled=None, on_progress=None)` 返回 `{added, skipped, failed}`。在 SQLite 写事务内再次检查路径，导入现有元数据与候选中的 AI 建议。盘点建议入库记录标为 `coarse`。进度回调为 `on_progress(position, path)`。
- `ai_tag_documents(db, paths, doubao_exe, force=False, cancelled=None, on_item=None)` 返回 `{done, failed}`。可指定 `ai_level="coarse"` 按文件名分批粗读，精读按每个代表文件前 1800 字装箱，每批最多 8 项及 10,000 字。单会话最多 80 项或 120,000 字，批间隔 1.5 秒。空正文标记为 `read_failed`。盘点和粗读每批最多 15 项，单会话最多 300 项，批间隔 1 秒。遇到限流立即停止后续批次。相似组的结果复用给每个成员。失败项为 `(path, error)`，项目回调为 `on_item(path, meta, error)`。取消在文件之间生效。
- `core.full_scan.classify_candidates_with_ai(candidates, doubao_exe=None, batch_size=15, cancelled=None, on_batch=None)` 以最多 15 个代表文件名为一批，返回 `{work_confirmed, need_review, ignored, errors}`。受影响的失败批次进入待确认并记录日志，全部执行批次失败时抛出 `DoubaoError`。回调 `on_batch(batch_result, completed)` 在每批完成时提供扩展到组成员的结果。
- `core.ai_client.summarize_document(path, text, doubao_exe=None)` 生成摘要、标签、日期、类型和实体。`parse_nl_query(query, today=None, doubao_exe=None)` 返回关键词、日期和分类。调用优先使用 UTF-8 stdin，遇到可识别的 stdin 不支持错误时回退到列表 argv。错误显示原始回复的前 150 字单行预览，完整输出保存在 `data/logs/`。精读可逐条恢复带未转义英文引号的 JSON 记录。
- `core.scanner.sync_directories(db, roots, remove_missing=True)` 返回 `{scanned, added, updated, removed, new_documents}`。同一卷上用可唯一匹配的文件标识识别移动，移除可用工作区内失效的索引记录，统计未入库文档。

`core.dedup.group_similar_documents(items_or_paths)` 返回相似文件组，第一项为代表文件。规范化 stem 完全相同可跨目录归组，长度至少为 4 的 stem 使用 0.88 相似度阈值与组初始文件名匹配。扩展名优先级为 DOCX、DOC、PPTX、PPT、XLSX、XLS、PDF。

## UI 模块

- `ui.library_dialog.LibraryDialog(master, db, config_path, *, roots=None, mode="A", autostart=False, from_onboarding=False, on_import=None, on_complete=None)` 管理工作区和入库。普通管理从扫描、复核到确认入库。首次建库时，A 自动入库，B 自动分类后等待确认，C 默认不勾选并允许另选文件。每页最多 300 行，勾选状态跨页保留。`on_import()` 通知主窗口刷新，首次建库成功时 `on_complete(dialog)` 通知向导完成。
- `ui.onboarding.OnboardingWizard` 依次显示环境配置与授权、选择工作区与首次建库。AI 模式须找到 CLI 并确认登录才能继续，离线模式自动配置本地入口。资料库回调确认建库完成后写入 `onboarding_done=True`。`SettingsDialog` 保留 CLI 路径、托盘、自启、快捷方式和右键菜单设置。
- `ui.tray_app.DocFinderApp` 管理窗口、托盘、子窗口单实例、同步和 AI 队列。AI 粗读和精读更新对应行、看板和进度。状态筛选可与格式和搜索叠加。全选当前可勾选当前条件下的全部文件，包含暂未渲染的结果。盘点、粗读和精读可打开实时任务日志。右侧分栏显示当前行的完整元数据与单文件操作。跨进程标签更新由每 1.5 秒读取一次 `data_version` 触发刷新。
- `ui.tag_dialog.show_tag_dialog(paths, db_path, master=None)` 打开标签编辑窗口。`launch_batch_tag_dialog(paths, db_path)` 提供资源管理器入口。
- 扫描、分类、入库、同步和 AI 请求在后台线程执行。工作线程通过队列发布结果，Tk 主线程用 `after()` 处理。拥有者窗口通过 `transient` 关联子窗口，重开时把已有实例提到前台。

V5 在保留旧索引和元数据的基础上新增内容指纹与独立的 BM25 多列索引。
`search(..., tags_and_name_only=False, fold_duplicates=False)` 可选择搜索范围与副本折叠。
指纹取文件大小和头尾各 4 KiB 的 SHA-1，同步时补齐旧记录。折叠后选取匹配项中修改时间最新的一条，
`duplicate_paths(content_hash, path)` 返回资料库中其余同指纹路径。

V6 为旧库追加空文档标记，无需重建条目表。精读和直读在调用 CLI 前确认空文档，保留手动标签。
