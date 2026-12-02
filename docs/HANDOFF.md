# Session Handoff State

## 1. 需求说明 (Requirements Summary)

- **业务背景与目标**：
  - 构建一个单页几何微课 Web App，面向初中生数学几何培优学习。
  - 用户上传或粘贴几何原题图片（支持 `Cmd/Ctrl + V` 粘贴、拖拽、文件选择），全自动执行多阶段多模型流水线处理，生成 1:1 还原原图、分步推导、动态生成 GeoGebra 交互式板书指令与中考规范书写过程，前台自动加载显示。
- **三阶段流水线架构（TextIn ➔ Gemini ➔ DeepSeek / Gemini）**：
  1. **阶段 1：TextIn / 去笔迹工具（底图物理清洗员）**：
     - 官方文档：[TextIn 智能手写涂鸦擦除 (text_auto_removal)](https://www.textin.com/document/text_auto_removal)
     - REST API 端点：`https://api.textin.com/ai/service/v1/handwritten_erase`
     - 职责：抹除试卷上的手写字、铅笔草稿、红笔批改与学生自画错误辅助线，输出黑白清晰印刷底图。
     - 严禁：不提取语义，不解析空间逻辑。
  2. **阶段 2：Gemini 本地 Antigravity RPC（空间视觉与题设转录员）**：
     - 职责：提取题干中所有文字与公式（转为标准 LaTeX），精准识别图中点线空间拓扑（延长线、相交、共线、垂直标、等长等角标），输出毫无歧义的纯文本几何命题描述。
     - 严禁：**严禁解题**，严禁输出任何证明步骤或辅助线构造。
  3. **阶段 3：DeepSeek / Gemini 推理架构师（深度证明与绘图架构师）**：
     - 支持模型：`deepseek-v4-pro`（旗舰深度推理）、`deepseek-flash`（极速推演）以及本地免费的 `gemini_rpc`；
     - 职责：接收阶段 2 转录的纯文本命题，开启深度思维链（Thinking），识别中考模型（旋转、隐圆、一线三垂直、费马点等），构造辅助线并输出无跳步证明，生成 GeoGebra 指令及前端契约 JSON。
     - 严禁：不直接接收原始图片，不参与图像预处理。
- **核心交互特色功能**：
  1. **全幅沉浸推演看板 & 任务终止**：推演看板完整覆盖左侧绘图区，实时流淌通俗进度日志并提供中止推演按钮（AbortController + `/api/cancel`）。
  2. **几何双关金句轮播与 AI 专属定制寄语**：推演看板底部展示数学几何双关趣味金句（墨墨背单词气泡风格），并在模型推演完成时自动展示基于题目模型特征的 AI 定制专属寄语。
  3. **单文件独立微课课件导出**：点击右对齐的“保存微课”按钮，弹窗支持自定义文件名与选择保存路径（跨平台支持 Mac/Windows），一键导出纯单文件 HTML（双击即开，零依赖）。
  4. **透明手写电子白板**：Canvas 批注涂鸦层，支持多色画笔、荧光笔、撤销与清空。
  5. **双模式几何图形重绘（横版 A4 PDF 导出）**：上传原题后可独立点击「📐 图形重绘」，支持「AI 矢量重绘（默认）」与「原图高清裁切」双模式切换，联动 TextIn 清洗开关，复用后台“图转文” Gemini 模型提取所有几何图形（多图分离输出独立 PDF），按横版 A4 居中占长宽 50%、四周留白 ≥25% 排版，通过浏览器标准下载到默认 `Downloads` 文件夹，并提供内嵌进度条与轻量结果预览弹窗。
  6. **追问外部大模型题词一键导出**：生成解题结果后激活「💬 导出题词」按钮，打包固定引导词、用户补充解题/知识范围要求、图转文（若有，并明确告知外部大模型原题在图转文还是附图中）与全部小问的思路及规范书写过程，一键自动复制并弹出可编辑预览窗。
  7. **中心化 `prompts/*.md` 热加载提词体系**：全部 6 套 AI 提词集中存放于 `prompts/` 目录（均带顶部说明注释，运行时自动剥离零 Token 浪费），修改保存即热生效。
- **架构设计要求与约束**：
  1. **插件式配置模式（Strategy / Registry 模式）**：
     - `plugins/base.py` 抽象出 `BaseCleaner`, `BaseTranscriber`, `BaseReasoner`；
     - `plugins/registry.py` 支持类路径反射加载与装饰器注册。
  2. **统一配置与凭据隔离 (`.env` + `config.json`)**：
     - `.env` 隔离存放敏感密钥，`config.json` 集中管理提供商与超参数；
     - 服务启动时强制自检凭据，缺失时在终端友好报错拦截。
  3. **中考教学与绘图铁律（单一信任源：`.antigravity/AGENTS.md`）**：
     - 视觉方位 1:1 对齐原图；
     - 第 1 步纯粹原图呈现（蓝色实线）；
     - 第 2 步起辅助线动态生长（亮黄虚线），首行必须以 `【💡 辅助线是怎么想到的？】` 开头并精准点出模型（如【一线三垂直（K字全等）】）；
     - 分步因果分行排版，末行必须使用 `==...==` 高亮核心结论，数学符号包裹 `$...$`。

---

## 2. 当前进度与已踩的坑 (Progress & Lessons Learned)

### 已实现并验证的功能与重构成果
1. **多模型插件流水线架构完全落成并投入实战**：
   - `plugins/cleaners/textin_cleaner.py`：TextIn 手写涂鸦擦除 REST 插件；
   - `plugins/transcribers/gemini_rpc_transcriber.py`：Gemini 题设与拓扑转录插件；
   - `plugins/reasoners/deepseek_reasoner.py`：DeepSeek SSE 流式深度推理与绘图插件；
   - `plugins/reasoners/gemini_rpc_reasoner.py`：Gemini RPC 本地免费推演插件；
   - `plugins/pipeline.py`：三阶段流水线编排器（含指纹缓存与分阶段耗时统计）。
2. **全屏沉浸推演看板与金句轮播系统**：
   - 解决了原小窗口过小遮挡问题，以全幅遮罩覆盖左侧计算区；
   - 实现了数学几何双关趣味金句轮播与 AI 个性化定制寄语（`MATH_GEOMETRY_QUOTES`）。
3. **“保存微课”按钮布局与离线单文件导出**：
   - 按钮移至与右侧“上传几何题目图片”卡片右对齐；
   - 支持跨平台原生目录选择与本地单文件保存。
4. **全项目代码深度体检与健康度重构**：
   - **死变量与冗余清理**：移除了 `config.py` 中的 `MAX_POLL_TIMEOUT_SECONDS`、`POLL_INTERVAL_SECONDS`、`ENV_VARS` 及废弃的 `claude` 模型；移除了 `solver.py` 中未使用的 `agy_rpc` 导入；移除了 `pipeline.py` 中的单模型旧缓存分支；
   - **Prompt Token 瘦身**：统一将 `.antigravity/AGENTS.md` 作为单一信任源，移除了 `prompts.py` 中数千字重复注入的旧规则，单次推演节省约 1000 个上下文 Token；修复了 `note_content` 重复注入与编号跳跃问题；
   - **底层网络通信复用**：将 `create_ssl_context` 和 `build_http_opener` 抽象收拢至 `utils.py`，供 `textin_cleaner` 与 `deepseek_reasoner` 共享；
   - **`viewer.html` 单文件内部模块化（方案 A）**：维持单个 HTML 文件的便携性与零依赖离线导出能力，将脚本按 7 大子系统清晰模块化归类并解耦金句轮播与执行轮询逻辑；
   - **文档与 README 同步更新**：精简了核心亮点说明，校准了启动命令（`python3 server.py`）并更新了文件架构说明。

### 探索中解决的重大问题与避坑经验 (Lessons Learned)
1. **`viewer.html` 拆分方案的选择（为何否决物理拆分为外联 CSS/JS）**：
   - **踩坑风险**：`viewer.html` 具备“保存单文件离线微课”功能（通过内存深克隆当前 DOM 并序列化导出）。若直接将 CSS/JS 抽离为独立的外部文件，导出的单文件一旦脱离本地目录就会失去样式与脚本；
   - **解决方案**：采取**方案 A（内部模块化解耦）**，在保持单个 HTML 自包含特性的前提下，在文件内部划分清晰的模块标头与逻辑边界，兼顾可维护性与零依赖便携性。
2. **Prompt 规范双重注入导致 Token 膨胀与模型混乱**：
   - **原因**：早先在 `prompts.py` 中硬编码了 `GEOGEBRA_AND_TEACHING_RULES`，重构后又动态读入了 `AGENTS.md`，两份大同小异的规则同时拼入 Prompt，浪费了大量 Token；
   - **解决方案**：统一由 `AGENTS.md` 担任单一信任源，`prompts.py` 仅保留精炼的后备降级，杜绝双重注入。
3. **缓存命名与多模型维度的绑定**：
   - **经验**：转录题干缓存必须严格带有模型后缀（如 `cache_{hash}_{model}_transcription.txt`），若回退使用不带模型的旧格式可能导致不同模型间的转录产物交叉污染。
4. **macOS SSL 证书链与代理拦截 ([SSL: CERTIFICATE_VERIFY_FAILED])**：
   - **解决方案**：在 `utils.py` 中统一提供绕过证书链阻断的 `create_ssl_context()` 及直连/代理切换的 `build_http_opener()`。
5. **超大原图（8~10MB）导致 TextIn 60 秒写超时**：
   - **解决方案**：后端 `utils.optimize_image_bytes` 自动调用 macOS 原生 `sips` 在 0.14 秒内将大图转为高清 JPEG（体积减少 92%+），彻底杜绝上传超时。
6. **DeepSeek 长思考假死与 Ellipsis 序列化异常**：
   - **解决方案**：改用 SSE 流式传输 (`stream: True`) + 3 秒控制台心跳输出；在 `prompts.py` 中引导模型完成草稿后立即输出 JSON；在 `utils.extract_json_from_text` 中增加对 `[ ... ]` 的过滤清洗，防止 Python AST 解析出无法序列化的 `Ellipsis` 对象。
7. **Gemini RPC 轮询停机条件误判与截断 JSON 解析异常 ('[' was never closed)**：
   - **踩坑风险**：`gemini_rpc_reasoner.py` 早先误将非终态的 `finishReason`（如 `FINISH_REASON_UNSPECIFIED`）作为完成判定，导致模型刚吐出第一批字符即提前跳出循环并销毁会话；加之模型截断后尾部缺少闭合括号，触发 AST 解析异常 `SyntaxError: '[' was never closed`；
   - **解决方案**：
     1. 在 `prompts.py` 尾部引入专属结束信标 `===END_OF_LESSON===`；
     2. 严格校验 `latest_status in DONE/COMPLETED` 或 `latest_finish_reason in STOP/END_TURN/MAX_TOKENS`，并结合 4 次连续文本无变化稳定检测；
     3. 维持深度推演模型 `gemini-4-hydrogen-high`，依托 json-repair 状态机自愈与精确流式停机检测支撑完整思考与生成闭环；
     4. 在 `utils.py` 中升级五级 JSON 自愈管线（阶段 5：括号栈反向闭合与截断数据补全 `repair_truncated_json`），即使输出被意外切断也能完整拯救已生成的几何小问与推导步骤；
     5. 在 `AGENTS.md` 中确立铁律：凡涉及性能影响、推理档位降级等重大权衡修改必须事先征得用户明确同意。
8. **前端渲染未定义函数抛错被宽泛 catch 误判为“连不上 server”**：
   - **踩坑风险**：推演全部成功且板书渲染完毕后，在渲染下方思路卡片时调用了未声明的 `escapeHtml(lesson.encouragement)` 触发 `ReferenceError`；由于 `submitProblem` 外层 `catch` 未区分异常类型，一律兜底显示“无法连接后台计算服务”，给用户造成后端掉线假象；
   - **解决方案**：在 [viewer.html](file:///Users/dean/Documents/math-tutor-workspace/viewer.html) 中补齐 `escapeHtml` 声明；将网络 `fetch` 与前台 DOM 渲染的 `try...catch` 逻辑严格解耦，网络层只报真实连接故障，DOM 渲染层做独立局部保护。
9. **保存微课无显式反馈 & 独立课件打开白屏卡死体验优化**：
   - **踩坑与痛点**：
     1. 保存微课提示原先仅写入右下角侧边栏底部的 `#statusBox`，在独立课件模式下 sidebar 为隐藏状态，弹窗关闭后用户处于屏幕正中心，完全看不到成功/失败反馈；
     2. 双击打开保存的 `.html` 独立课件时，在 CDN 下载大体积 GeoGebra 引擎（`webSimple.nocache.js` 等）期间，画板区域为原生白色空白方块，用户误以为系统卡死崩溃；
   - **解决方案**：
     1. **全局悬浮 Toast 消息系统**：在 [viewer.html](file:///Users/dean/Documents/math-tutor-workspace/viewer.html) 引入毛玻璃顶部居中 Toast 系统（`showToast(html, type, duration, actionBtn)`），保存成功时弹出精致的卡片提示，并附带“📂 在文件夹中查看”快捷按钮；保存失败或未输文件名时同步弹出醒目警告；
     2. **GeoGebra 沉浸式 Loading 遮罩**：在 `#ggb-wrapper` 内部引入具有深色毛玻璃、数学几何光环、动态进度条的 `#ggbLoadingOverlay`；在引擎 `appletOnLoad` 就绪后平滑淡出（fade out），并设有 12s 超时防焦虑文案；
     3. **单文件导出清洗与持久化**：在 `buildStandaloneHtmlDoc()` 中重置 Loading 遮罩状态并清空任何 Toast 运行态，确保生成的单文件课件在任意电脑双击打开时，画板第一瞬间展示精致加载动画，加载完毕顺畅淡出。
10. **引入 `json-repair` 状态机替代零散正则 & DeepSeek 超时兜底逻辑修复**：
    - **踩坑风险**：
      1. 依赖零散正则表达式和 `ast.literal_eval` 修补模型随手打错的符号（如分号 `;`、句号 `。`、缺失逗号、嵌套引号、截断）属于治标不治本，且代码冗长重复；
      2. `deepseek_reasoner.py` 在达到超时上限（正文为 0 字符）时误将打草稿的 `reasoning_content` 当成最终 JSON 传给解析器导致报语法错误；
    - **解决方案**：
      1. 引入状态机级的通用修复库 `json-repair`（`0.64.9`），在 [utils.py](file:///Users/dean/Documents/math-tutor-workspace/utils.py) 删除了手写的 `repair_truncated_json()` 及冗长的多阶段正则/`ast.literal_eval` 冗余代码，精简为「阶段 1 标准 `json.loads` ➔ 阶段 2 `_protect_latex_backslashes` + `repair_json` 状态机自愈」两级架构，兼顾 LaTeX 公式无损保护与任意异常符号/截断恢复；
      2. 在 [deepseek_reasoner.py](file:///Users/dean/Documents/math-tutor-workspace/plugins/reasoners/deepseek_reasoner.py) 剔除把思维链当 JSON 的错误逻辑；移除曾导致长思考在 8182 chunks 撞墙的硬编码 `max_tokens: 8192`（恢复官方默认 64K 思考+正文总预算），并新增 `finish_reason` 监控与超时友好提示。
11. **模型版本单点可配置化改造（方案 A）与模型配置简化**：
    - **背景**：此前升级模型版本需同时修改前端 HTML 与后端 6+ 个文件的硬编码默认值；
    - **解决方案**：
      1. 在 [`config.json`](file:///Users/dean/Documents/math-tutor-workspace/config.json) 集中管理 `models` 节点（`model_map`、`reasoner_options`）；推理模型保留 `gemini-4-neon-high`（`MODEL_PLACEHOLDER_M532`，默认）、`gemini-4-carbon-medium`（`MODEL_PLACEHOLDER_M437`）、`gemini-4-carbon-high`（`MODEL_PLACEHOLDER_M427`）与 `deepseek-v4-pro` 四个选项，并将推理超时放宽至 900 秒（15 分钟）；图转文字模型仅在后端配置为 `gemini-4-neon-high`（`MODEL_PLACEHOLDER_M532`），前端隐藏具体转录模型选择框，用户只需勾选“是否图转文字”；
      2. [`config.py`](file:///Users/dean/Documents/math-tutor-workspace/config.py) 导出动态读取函数 `get_frontend_models_config()`、`get_model_id()` 与 `DEFAULT_MODEL_SLUG` / `DEFAULT_TRANSCRIPTION_MODEL_SLUG`，[`server.py`](file:///Users/dean/Documents/math-tutor-workspace/server.py)、[`solver.py`](file:///Users/dean/Documents/math-tutor-workspace/solver.py)、[`pipeline.py`](file:///Users/dean/Documents/math-tutor-workspace/plugins/pipeline.py) 与各插件全面移除模型字符串硬编码；
      3. 后端提供 `GET /api/models` 接口，[`viewer.html`](file:///Users/dean/Documents/math-tutor-workspace/viewer.html) 启动时自动拉取并渲染推理模型下拉列表。后续升级或增减模型仅需编辑 [`config.json`](file:///Users/dean/Documents/math-tutor-workspace/config.json) 这 1 个文件即可热生效。
12. **试卷清洗与图转文字完全解耦**：
    - **改进内容**：
      1. 前端 [`viewer.html`](file:///Users/dean/Documents/math-tutor-workspace/viewer.html) 新增独立复选框 **「🧹 是否清洗试卷 (TextIn 去手写涂鸦)」**（默认不勾选，仅勾选时才调用 TextIn），支持与「📝 是否图转文字」自由组合 4 种流水线模式；并优化了 `#dsNotice` 提示的排版防换行挤压；
      2. 后端 [`server.py`](file:///Users/dean/Documents/math-tutor-workspace/server.py)、[`solver.py`](file:///Users/dean/Documents/math-tutor-workspace/solver.py) 与 [`pipeline.py`](file:///Users/dean/Documents/math-tutor-workspace/plugins/pipeline.py) 透传 `enableCleaning` / `enable_cleaning`，按清洗状态隔离缓存键，并动态更新推演看板的激活阶段条。
13. **Antigravity 2.34.0+ 双通道本地 RPC 探测兼容**：
    - **踩坑经验**：Antigravity 2.34.0 起 `language_server` 改为 `--read_host_bridge_token_from_stdin`，不再把 `--csrf_token` 暴露在 `ps aux` 命令行，导致旧版探测返回 0 个进程启动失败；
    - **解决方案**：在 [`utils.py`](file:///Users/dean/Documents/math-tutor-workspace/utils.py) 升级 `discover_local_antigravity_server()` 为双通道：首选扫描 `~/.gemini/antigravity/daemon/*.json`（读取 `httpPort` 与 `csrfToken` 并通过 `GetUserStatus` 验证存活），后备兼容扫描 `language_server` 与 `/bin/agy --hub` 进程。
14. **Gemini RPC 轮询防误杀、截断防切尾与禁调工具约束**：
    - **踩坑经验**：
      1. `GENERATING` 状态下仅停顿 8 秒（4 次轮询）就被误杀对话，且 `utils.py` 原本用 `rfind("}")` 会把截断 JSON 末尾已生成的坐标切丢；
      2. `Gemini 4 Carbon` 吞吐极慢（~36~65 字节/秒）易超时；且 `build_reasoner_prompt()` 漏写禁止调工具约束，导致模型在思考末段误触工具步骤卡死；
    - **解决方案**：
      1. 在 [`gemini_rpc_reasoner.py`](file:///Users/dean/Documents/math-tutor-workspace/plugins/reasoners/gemini_rpc_reasoner.py) 改为综合监控「步数 + 思考长度 + 正文文本」，`GENERATING` 状态容忍静默阈值提升至 60 秒（30 次轮询），并修复纯思考阶段 `think_len` 日志统计；
      2. 在 [`utils.py`](file:///Users/dean/Documents/math-tutor-workspace/utils.py) 新增 `_slice_json_root()` 大括号深度追踪，截断时保留末尾全文交由 `json-repair` 补全；
      3. 在 [`prompts.py`](file:///Users/dean/Documents/math-tutor-workspace/prompts.py) 的 `build_reasoner_prompt()` 补齐 `Do NOT call any tools` 强约束，默认主力推理模型设为高速高精度的 `gemini-4-neon-high`。
15. **GeoGebra 安全执行网关（终结画板黑框报错弹窗）**：
    - **踩坑经验**：大模型连续手写 200+ 行 GeoGebra 指令时，反复出现伪指令（`ShowObject`、`SetOpacity`）、小写点名被误解析为 Vector（`rayEndM=(x,y)` 导致 `Undefined variable`）、以及串行手滑（`ShowLabel(angACD, "#94A3B8")`）；
    - **解决方案**：
      1. 在 [`viewer.html`](file:///Users/dean/Documents/math-tutor-workspace/viewer.html) 构建统一的 GeoGebra 安全执行网关：小写 `(x,y)` 点名自动升级为首字母大写 Point、伪指令自动翻译（`ShowObject`/`SetOpacity`/`SetLineColor`/`SetLineWidth`/`SetLabel`）、`ShowLabel(obj, "#color")` 串行笔误自动纠偏为 `SetColor`、样式指令执行前做严格参数签名校验与 `ggbApp.exists()` 存在性防呆，并在 `appletOnLoad` 中显式调用 `setErrorDialogsActive(false)`；
      2. 同步在 [`.antigravity/AGENTS.md`](file:///Users/dean/Documents/math-tutor-workspace/.antigravity/AGENTS.md) 补齐相关绘图铁律；
      3. **未来长期治本方向（待选）**：可考虑演进为「声明式几何 JSON ➔ 前端编译器」，由前端确定性生成 GeoGebra 指令，彻底免去模型手写 DSL。
16. **双模式几何图形重绘（`plugins/redraw.py`）与 AI 矢量虚线防脑补**：
    - **实现成果**：新增 [`plugins/redraw.py`](file:///Users/dean/Documents/math-tutor-workspace/plugins/redraw.py) 与 `server.py` 异步任务 API（`/api/redraw`、`/api/redraw/status`、`/api/redraw/download`、`/api/redraw/cancel`），依赖轻量库 `pillow`、`reportlab`、`svglib`（纯 Python SVG 渲染无需 `libcairo`），复用后台“图转文”模型（`DEFAULT_TRANSCRIPTION_MODEL_SLUG`）与 TextIn 清洗缓存；
    - **踩坑经验**：原图体积较小（~240KB 含多图）时，视觉模型容易把 JPEG 压缩发虚或语义上类似“原三角形”的实线脑补成 `stroke-dasharray="6,4"` 虚线；
    - **解决方案**：在 [`prompts/redraw_vector.md`](file:///Users/dean/Documents/math-tutor-workspace/prompts/redraw_vector.md) 中加入 `SOLID vs. DASHED STRICT RULE`，强制默认全为实线，严禁因印刷偏浅或语义脑补画虚线，同时在预览弹窗提供一键切「✂️ 原图高清裁切」兜底。
17. **追问外部大模型题词导出与中心化 `prompts/*.md` 热加载重构**：
    - **实现成果**：
      1. 在 [`solver.py`](file:///Users/dean/Documents/math-tutor-workspace/solver.py) 将 `problemDescription`（`lesson.transcription`）与用户补充解题要求（`lesson.extraNote`）一并持久化进 `lesson.js`；
      2. 在 [`viewer.html`](file:///Users/dean/Documents/math-tutor-workspace/viewer.html) 新增模块 9（导出追问大模型题词），支持自动区分有无图转文（并在提词正文明确告知后续大模型原题在图转文还是附图中）、自动注入最高优先级「用户补充解题与知识范围要求」、一键自动复制并弹窗预览；
      3. 将散落各处的 6 套提词全部抽离至 `prompts/*.md`（[`transcription.md`](file:///Users/dean/Documents/math-tutor-workspace/prompts/transcription.md)、[`reasoner.md`](file:///Users/dean/Documents/math-tutor-workspace/prompts/reasoner.md)、[`direct_solve.md`](file:///Users/dean/Documents/math-tutor-workspace/prompts/direct_solve.md)、[`redraw_vector.md`](file:///Users/dean/Documents/math-tutor-workspace/prompts/redraw_vector.md)、[`redraw_crop.md`](file:///Users/dean/Documents/math-tutor-workspace/prompts/redraw_crop.md)、[`followup_export.md`](file:///Users/dean/Documents/math-tutor-workspace/prompts/followup_export.md)），重构 [`prompts.py`](file:///Users/dean/Documents/math-tutor-workspace/prompts.py) 为热加载引擎；
    - **避坑规范**：
      1. `prompts/` 目录**严禁放入 `__init__.py`**，确保 `import prompts` 始终加载根目录模块 `prompts.py` 而不被命名空间包遮蔽；
      2. 每个 `.md` 顶部使用 `<!-- ... -->` 详述用途与占位符，`prompts.py` 加载时自动剥离注释，采用 `{{KEY}}` 显式替换避免与 JSON `{}` 和 LaTeX 公式冲突。

---

## 3. 关键代码资产 (Key Code Assets)

- **流水线插件与架构核心**：
  - [`config.json`](file:///Users/dean/Documents/math-tutor-workspace/config.json)：系统外部配置与模型超参数集中管理。
  - [`.env`](file:///Users/dean/Documents/math-tutor-workspace/.env) 与 [`.env.example`](file:///Users/dean/Documents/math-tutor-workspace/.env.example)：敏感 API 凭证管理文件（受 `.gitignore` 保护）。
  - [`plugins/base.py`](file:///Users/dean/Documents/math-tutor-workspace/plugins/base.py)：三大角色抽象基类 (`BaseCleaner`, `BaseTranscriber`, `BaseReasoner`)。
  - [`plugins/registry.py`](file:///Users/dean/Documents/math-tutor-workspace/plugins/registry.py)：热插拔插件注册表与动态工厂。
  - [`plugins/pipeline.py`](file:///Users/dean/Documents/math-tutor-workspace/plugins/pipeline.py)：三阶段流水线调度器（含指纹缓存与耗时统计）。
  - [`plugins/redraw.py`](file:///Users/dean/Documents/math-tutor-workspace/plugins/redraw.py)：双模式几何图形提取、重绘与横版 A4 居中 50% 留白 PDF 引擎。
  - [`plugins/cleaners/textin_cleaner.py`](file:///Users/dean/Documents/math-tutor-workspace/plugins/cleaners/textin_cleaner.py)：TextIn 去手写清洗器。
  - [`plugins/transcribers/gemini_rpc_transcriber.py`](file:///Users/dean/Documents/math-tutor-workspace/plugins/transcribers/gemini_rpc_transcriber.py)：Gemini 空间拓扑与题设转录器。
  - [`plugins/reasoners/deepseek_reasoner.py`](file:///Users/dean/Documents/math-tutor-workspace/plugins/reasoners/deepseek_reasoner.py)：DeepSeek SSE 流式深度推理与板书架构师。
  - [`plugins/reasoners/gemini_rpc_reasoner.py`](file:///Users/dean/Documents/math-tutor-workspace/plugins/reasoners/gemini_rpc_reasoner.py)：本地 Antigravity Pro 免费极速推演架构师。
- **服务、调度、提词与通用工具**：
  - [`server.py`](file:///Users/dean/Documents/math-tutor-workspace/server.py)：集成启动凭证自检、多线程 HTTP 服务、`/api/redraw*` 图形重绘异步任务、`/api/prompts/followup` 模板下发与全链路 DEBUG 日志记录。
  - [`solver.py`](file:///Users/dean/Documents/math-tutor-workspace/solver.py)：流水线总入口与微课持久化调度（含 `transcription` 与 `extraNote` 持久化）。
  - [`config.py`](file:///Users/dean/Documents/math-tutor-workspace/config.py)：全局 DEBUG 日志器、配置加载与路径常量导出。
  - [`prompts.py`](file:///Users/dean/Documents/math-tutor-workspace/prompts.py) 与 `prompts/*.md`（6 个带顶部说明注释的热加载模板）：中心化 AI 提词管理引擎（以 `.antigravity/AGENTS.md` 为单一信任源，自动剥离注释块）。
  - [`utils.py`](file:///Users/dean/Documents/math-tutor-workspace/utils.py)：原生直连 `agy_rpc`、双通道 Antigravity RPC 探测（daemon 文件 + 进程扫描）、`json-repair` 状态机自愈与 `_slice_json_root()` 截取、原生 `sips` 图像瘦身引擎与统一网络 Opener 工厂。
  - [`viewer.html`](file:///Users/dean/Documents/math-tutor-workspace/viewer.html)：单页 Web App 主界面（模块化 9 大系统：Canvas 手绘层 + GeoGebra 安全执行网关 + 核心控制器 + 上传控制 + 几何金句轮播 + 任务看板 + 独立课件导出 + 图形重绘与预览 + 追问大模型题词导出）。
  - [`README.md`](file:///Users/dean/Documents/math-tutor-workspace/README.md)：项目技术文档与使用部署说明。
- **测试与验证手段**：
  - 全量 Python 文件语法编译：`python3 -m py_compile *.py plugins/*.py plugins/*/*.py`
  - 插件凭据与工厂可用性检测：`python3 -c "from plugins import PipelineManager; from config import load_app_config; PipelineManager(load_app_config()).validate_all()"`
  - 服务本地运行：`python3 server.py`
