# PCWEngine 设计文档集

PCWEngine 是一个面向 Windows 的高精度航空航天模拟核心，不含玩法与渲染。
核心层由 AI 系统主导实现与测试，人工主要介入渲染/表现层与验收。

## 文档索引
- 00_Charter：目标、非目标、约束
- 01_Architecture：系统分层与模块边界
- 02_SimCore_TimeAndState：时间语义、步长调度、状态模型
- 03_ReferenceFrames：参考系与空间转换
- 04_DomainModels：各域物理模型与扩展接口
- 05_Builder_DataModel：建造/拼接数据模型
- 06_AIAgent_Protocol：AI 操控协议与权限
- 07_RenderHost：渲染宿主与电影模式
- 08_Multiplayer：多人同步
- 09_Performance_Budget：4GB 预算与 LOD
- 10_Verification：精度验收基准
- 11_Roadmap：里程碑
- 12_OpenItems：待定项

> 人工测试/签核请直接看：**`HUMAN_TEST_GUIDE.md`**（一键预检、REPL 剧本、第一次飞行 3D 人工剧本、签核流程）。

## 第一次飞行 3D 交互 Demo（Python UI + Rust 核心，2026-12-28）

本期交付一个可一键启动的 3D 交互 Demo「第一次飞行」：打开窗口即看到发射台上的三件式火箭与发射场，Juno 风格相机自由观察，点火/节流并由真实引擎状态驱动起飞；HUD 与所有遥测来自 `pcw-headless serve` 的 `pcw/1` 快照/查询/事件。物理权威仍是 Rust 核心，Python UI 只读消费 + 发送合法控制命令（`source` 固定 `human:pcw_ui`），不实现物理、不推算物理量冒充遥测、不回写状态。

### 启动（一键）
前置：Windows 10/11 x64、Rust 工具链、Python 3.12（本机 `py` → `D:\app\Python312\python.exe`）+ PySide6 6.12.1（`py -m pip install -r requirements.txt`）。
```powershell
cd D:\PCWEngine
.\start_ui.bat                       # 根目录一键启动（可双击；参数透传，如 .\start_ui.bat --ui-smoke）
.\scripts\run_ui.ps1                 # 检查/必要时 cargo build --release -p pcw-headless，然后启动 UI
# 或手动：
cargo build --release -p pcw-headless
py -m pcw_ui                          # 等价于 scripts\run_ui.ps1 的启动部分；可用 --scenario / --exe / --width / --height
```
- 默认场景 `scenarios/rocket_first_flight.json`（3 个零件直立装配，无脚本命令）；窗口默认 1440×900，最小 1280×800。
- 重置 = 终止当前 `pcw-headless serve` 子进程并以同一 `AssemblyDocument` 序列化场景重启新会话；引擎 I/O 在后台线程，不阻塞渲染线程。
- UI 实测栈：PySide6 6.12.1 + Qt Quick 3D（QQuickView，Direct3D11），无 Node/Web、无外网资源。

### 交互说明
- **相机**：右键拖动环绕；中键拖动平移；滚轮朝光标/焦点缩放；左键双击或 `F` 聚焦并跟随火箭（随高度移动并保留地面/地平线参照）；`H` 视角重置；底部按钮可切换跟随/重置视角。
- **选择与信息**：鼠标悬停高亮零件；左键单击选中并显示右侧零件信息卡（名称、类别、干质量、当前质量、推进剂余量、发动机推力/Isp，来自零件目录 + 当前引擎 State/Derived）；点击空白处取消选中。
- **飞行控制**：底部「点火 / 发射」按钮或 `空格`（节流自动拉满到 100% 并点火）；节流滑块 0–100%（可拖动，滚轮 ±5%）；`X` / `Shift` 加 10%，`Z` / `Ctrl` 减 10%，起飞后可实时改变；顶栏时间倍率 `1×/2×/5×/10×/50×`（也可按 `1`–`5`）；暂停/继续（`P`）；`重置任务`（`R`，直接终止子进程并按当前装配重启新引擎会话）。
- **HUD**：顶栏 T+、倍率、暂停/继续、重置、FPS、引擎在线状态与 RTT；左侧遥测（高度、垂直速度、总速度、总质量、推进剂 kg/% 与进度条、节流阀、推力、推重比、引擎状态、着陆状态）；右侧事件日志（中文摘要，如发动机点火/关机、离台、接触/着陆等）与零件信息卡；底部主控制条。中文界面，面板不遮挡火箭默认视角。
- **尾焰/特效**：只在核心 `engine_active && thrust_n > 0` 时显示，强度按 `thrust_n / 最大额定推力` 映射；节流为 0 或推进剂耗尽时核心 `thrust_n=0`，尾焰严格隐藏；发射台烟尘为可选纯表现层。
- **坐标/单位**：统一 SI；物理坐标（约 6.37e6 m）到以发射台为原点、Y 向上的本地切平面渲染坐标的换算全部集中在 `pcw_ui/render/coordinates.py`（双精度换算后再交给 GPU）；机体 +Z 指向地面（推力方向机体 −Z），更大的零件 +Z 位于更下方，详见 `coordinates.py` 注释。

### 分层与文件
```
pcw_ui/
  __main__.py            入口：默认交互窗口 / --ui-smoke / --evidence-dir / --auto-smoke（见 smoke.py）
  smoke.py               无界面自动冒烟（真实引擎 pcw/1，tick 0 满推力 step 600 tick + 熄火检查）
  engine/                client.py（serve 子进程 + JSON-lines + 事件通知）、driver.py（后台线程实时时钟、合并 batch、暂停/倍率/重置）、types.py
  model/                 catalog.py（PartCatalog 只读解析 + 未知 def 兜底）、assembly.py（AssemblyDocument/PartPlacement，可序列化场景 JSON）、visual.py（视觉形状/颜色映射，独立于物理目录）
  render/                scene.py（SceneView 抽象 + RenderSnapshot/SceneDescription）、qt_scene.py（QtQuick3D 实现）、coordinates.py（唯一坐标转换模块）、camera.py（Juno 风格相机）、picking.py（射线-圆柱拾取）
  ui/controller.py       QObject 控制器/视图模型：连接 driver→Qt 队列信号→RenderBridge/SceneView；键盘/选择/遥测/HUD 格式化；不直接接触协议
  qml/Main.qml           3D 场景（天空/环境光/方向光阴影/地形/发射台/网格/程序化数据驱动火箭/尾焰）+ 中文 HUD/面板/控件
  qml/HudButton.qml      通用按钮组件
  tests/                 pytest：模型/坐标/相机/拾取、自动冒烟、engine driver 实时时钟/暂停/倍率/重置、UI 冒烟
scenarios/rocket_first_flight.json   三件式首飞场景
scripts/run_ui.ps1                   一键启动脚本
requirements.txt                     PySide6==6.12.1、pytest==9.2.0
reports/first_flight/                证据：截图、measurements.md、evidence.json、auto_smoke.json
```
- 分层边界：`ui`/`engine`/`model` 只面向 `SceneView` 接口与渲染 DTO；替换视口后端（如未来行星尺度/复杂网格/大量粒子）不波及上层。
- 渲染完全数据驱动：零件位置/尺寸来自 `AssemblyDocument + PartCatalog`，增改零件/装配不改渲染代码；未知 def 有通用盒形兜底几何；胶囊/储罐/发动机程序化建模按目录尺寸真实比例（控制舱 2.5×2.5×3.0、储罐 1.2×1.2×1.6、发动机 1.0×1.0×1.4），另按附着间隙生成数据驱动转接环。
- 编辑态与飞行态分离：编辑只发生在 `AssemblyDocument`，启动/重置时生成场景 JSON 交给新引擎会话；未来 VAB 编辑器只需在文档层增删改并接入吸附/对称/撤销/Gizmo。
- 核心只读扩展（向后兼容）：`Query::PartCatalog` + `Derived` 新增 `engine_active/thrust_n/mass_flow_kg_s/thrust_to_weight/vertical_speed_m_s/horizontal_speed_m_s`，详见 `06_AIAgent_Protocol.md` 实现附录与 `12_OpenItems.md` 决策记录。

### 自动冒烟、测试与验收证据
```powershell
cargo test --workspace                                      # 41 项（核心单测 + 协议/渲染/场景集成测试）
.\target\release\pcw-headless.exe verify --out reports      # 保持 B1–B8 8/8
py -m pytest pcw_ui/tests                                   # 8 项（含 UI 冒烟）
py -m pcw_ui.smoke --report reports\first_flight\auto_smoke.json   # 无界面首飞自动冒烟 A
py -m pcw_ui --ui-smoke --screenshot reports\first_flight\smoke_prelaunch.png
py -m pcw_ui --evidence-dir reports\first_flight            # 脚本化首飞流程采集截图/数据表
```
- **自动冒烟 A 实测**（`scenarios/rocket_first_flight.json`，tick 0 直接发送 `throttle=1.0`，步进 600 tick = 30 s）：
  - 初始湿重 3060 kg / 推进剂 1140 kg；出现 `EngineIgnition`；
  - 30 s 末：高度 **4986.20 m**（>1000 m），垂直速度/总速度 **351.84 m/s**，质量 **2527.97 kg**，推进剂 **607.97 kg**，`landed=false`，推力 **60.00 kN**，质量流率 **17.7342 kg/s**，TWR **2.42**；
  - 质量与推进剂每 100 tick 采样严格单调下降；30 s 推进剂消耗 532.03 kg，与 `F·t/(Isp·g0)=60000×30/(345×9.80665)=532.03 kg` 相对误差 4.7e-14；
  - 节流归零后 `engine_active=false`、`thrust_n=0`、`mass_flow_kg_s=0`；继续滑行 3 s 速度 351.35 → 321.94 m/s（不再加速）。
- **证据目录** `reports/first_flight/`：`01_prelaunch.png`（发射前）、`02_liftoff.png`（点火离台后）、`03_hud_selected_part.png`（选中储罐与信息卡）、`04_engine_cutoff.png`（节流归零熄火）、`05_telemetry_closeup.png`（遥测 HUD 特写）、`smoke_prelaunch.png`（UI 冒烟截图）、`measurements.md`（实测数据表）、`evidence.json`、`auto_smoke.json`。
- **人工剧本与签核**：见 `HUMAN_TEST_GUIDE.md` 第 4A 节（逐步操作、预期现象与记录项）。已知限制：仅交付「第一次飞行」最小闭环；未实现 VAB 拖拽装配、分级/分离、轨道地图、录制回放 UI、复杂美术资产、多人；发射台台面视觉偏置见 `12_OpenItems.md`。

### 后续路线（本期不实现，仅定义边界）
- 装配编辑命令/挂点/旋转/对称/撤销：只在 `pcw_ui/model/AssemblyDocument` 与未来编辑器层扩展，启动/重置时生成场景 JSON，引擎会话不感知编辑细节。
- 分级/分离：由核心 `Builder/Structure` 域建模，UI 只消费 Derived/Events 并发送核心合法命令。
- 轨道地图：独立地图视图消费核心轨道根数/参考系只读数据，不改本地切平面主视图坐标约定。
- 相机脚本/录制回放：相机脚本只驱动 `render/camera.py`；录制回放复用核心 `RecordStart/RecordStop/Replay` 与 `PCWRecording/1`，UI 仅做控制面板与状态展示。

## 给 AI 执行系统的指令
1. 按 01–04 实现核心库与无头进程，按 06 暴露协议。
2. 按 10 的基准跑自主测试，产出报告。
3. 人工介入范围：07 渲染层、10 的验收签核、12 的开放项决策。
4. 任何偏离本文档的决策，记录到 12_OpenItems.md 并标注影响。

---

## 实现状态（AI 执行，2026-12-28）

### 仓库结构
```
Cargo.toml                      Rust workspace（5 个 crate；仅依赖 serde / serde_json，验证辅助在 Windows 上加 windows-sys）
.github/workflows/ci.yml        CI 自动化门禁（Windows + Linux 矩阵；渲染/人工交互之前的所有自动化测试）
crates/pcw-core/                核心库：时间/状态/参考系/积分器/建造/域模型/命令与查询/录制回放/多人同步
  src/{math,physics,event,frames,state,integrator,builder,scheduler,scenario,derived,world,command,recorder,sync,simulation}.rs
  src/domain/{mod,propulsion,orbit,atmosphere,ocean,ground,thermal,structure}.rs
crates/pcw-verify/              可执行验收基准 B1–B8（scenarios.rs / benches.rs / report.rs）
  tests/scenarios.rs            15 项跨域/边界/交互/同步集成测试（CI 直接运行）
crates/pcw-protocol/            版本化协议 pcw/1：EngineSession、stdio/TCP JSON-lines、C ABI（include/pcw_protocol.h）
crates/pcw-headless/            无头 CLI：run / record / replay / serve / verify / export-scenarios / models / version
crates/pcw-render-host/         只读渲染宿主占位 crate（消费快照/事件、表现层插值；不含 GPU/窗口）
scenarios/*.json                10 个固化的可审阅场景（由 export-scenarios 生成）
reports/verification_report.md|json   AI 自测报告（阈值标注草案，待人工签核）
reports/human_check_report.md    最近一次自动化门禁结果（H01–H14）；human_signoff_template.md 为签核模板
scripts/human_check.py           自动化门禁 / 人工介入一键预检（cargo test / verify / CLI / 协议 / TCP / C ABI ctypes / REPL 冒烟）
HUMAN_TEST_GUIDE.md              人工测试介入指南（复跑、REPL 剧本、签核、故障排查）
examples/serve_demo.jsonl       协议演示请求脚本（serve --script）
examples/rocket_assembly_recording.json  录制/回放样例（PCWRecording/1，700 tick，含 2 条脚本输入）
tools/pcwtools/                 可选 Python 标准库辅助包（repl 交互控制台 / verify 汇总 / 场景导出 / 协议客户端）
pcw_ui/                         第一次飞行 3D 交互 Demo（PySide6 + Qt Quick 3D；engine/model/render/ui 分层 + pytest）
  qml/Main.qml, qml/HudButton.qml  3D 场景 + 中文 HUD/面板/控件
  tests/                        8 项 pytest（模型/坐标/相机/拾取、自动冒烟、实时时钟驱动、UI 冒烟）
scenarios/rocket_first_flight.json  三件式首飞场景（人工交互，无 commands）
scripts/run_ui.ps1              一键构建/启动 3D Demo
requirements.txt                Python 依赖（PySide6==6.12.1、pytest==9.2.0）
reports/first_flight/           首飞证据（截图、measurements.md、evidence.json、auto_smoke.json）
```
各文档的实现附录：`06`（协议报文/权限/兼容策略/C ABI）、`08`（同步细节）、`10`（基准实现与实测结果）、`12`（全部决策记录与开放项状态）。

### 常用命令（Windows PowerShell，仓库根目录）
```powershell
cargo test --workspace                          # 41 项：核心单测 + 协议/渲染/场景集成测试
cargo build --release --workspace --locked
.\target\release\pcw-headless.exe verify --out reports   # 跑 B1–B8 并写报告；0=全过 2=有未过
.\target\release\pcw-headless.exe export-scenarios --out scenarios
.\target\release\pcw-headless.exe run --scenario scenarios\rocket_assembly_launch.json --ticks 700
.\target\release\pcw-headless.exe record --scenario scenarios\rocket_assembly_launch.json --ticks 700 --out examples\rocket_assembly_recording.json
.\target\release\pcw-headless.exe replay examples\rocket_assembly_recording.json
.\target\release\pcw-headless.exe serve --scenario scenarios\rocket_assembly_launch.json --script examples\serve_demo.jsonl
.\target\release\pcw-headless.exe serve --scenario scenarios\rocket_assembly_launch.json --tcp 127.0.0.1:8765
.\target\release\pcw-headless.exe models
# 可选：Python 辅助
$env:PYTHONPATH = "D:\PCWEngine\tools"; python -m pcwtools summary
$env:PYTHONPATH = "D:\PCWEngine\tools"; python -m pcwtools demo-client --scenario scenarios\rocket_assembly_launch.json
# CI 同等门禁 / 人工介入预检（H01–H14；CI 直接调用同一脚本）
python scripts\human_check.py                   # 全量；--fast 跳过 cargo test
$env:PYTHONPATH = "D:\PCWEngine\tools"; python -m pcwtools repl --scenario scenarios\rocket_assembly_launch.json
```

### CI 自动化门禁（渲染/可视化/人工交互之前全量自动测试）
- 工作流：`.github/workflows/ci.yml`，在 `push`（main/master）、`pull_request`、`workflow_dispatch` 触发；`windows-latest` + `ubuntu-latest` 双平台矩阵，`fail-fast: false`。
- 步骤：`cargo build --release --workspace --locked` → `python scripts/human_check.py`（H01–H14）→ 上传 `reports/` 工件（verification + gate 报告）。
- 覆盖：41 项 `cargo test`（`pcw-core` 16、`pcw-protocol` 8、`pcw-render-host` 2、`pcw-verify/tests/scenarios.rs` 15）+ B1–B8 基准 + 场景导出 + run/record/replay + stdio `serve --script` + `EngineClient` 权限/审计 + `ctypes` 实际加载 C ABI + REPL 管道冒烟 + 真实 TCP `serve --tcp` 往返。
- 本地复现 CI：`cargo build --release --workspace --locked; python scripts\human_check.py`（退出码 0 即绿）。
- 规则：在上述门禁绿灯前不进入 M5 渲染/可视化与人工交互验收；推送/PR 时由 GitHub 托管运行（本仓库若未配置 remote，则以本地等价脚本为准）。

### 自主验收结论（AI 自测，release/Windows x86_64）
- 测试：`pcw-core` 16 项单元测试、`pcw-protocol` 8 项集成测试、`pcw-render-host` 2 项测试、`pcw-verify` 场景/域/交互/同步集成测试 15 项，共 **41 项全部通过**；另 `py -m pytest pcw_ui/tests` 8 项通过。
- 集成测试覆盖：10 个样例场景的确定性与 JSON 往返、非法配置快速失败、脚本命令经命令总线起飞/关机/滑行（重复运行哈希一致；Windows 实测 `state_hash=30b9138d85feb920`）、交互油门起飞与 Liftoff/Cutoff 事件、海洋浮力平衡、地面漫游切向牵引（修复每 tick 重力法向冲量摩擦抵消牵引的缺陷）、再入热节点升温与一次性过热、三种轨道积分器能量守恒与一致性、齐奥尔科夫斯基火箭方程、结构超载解体与因果链、FFRE 占位告警、快照恢复/增量快照/稀疏历史窗口、定时事件与查询、多人同步权威状态机与重连。
- 基准：**B1–B8 全部 8/8 通过**（B1 7.45e-8；B2 2.27e-5；B3 1.11e-4；B4 0 m；B5 最大 v/c < 1 且 401 次钳制；B6 0 不一致；B7 0 不一致；B8 峰值 204.87 MiB）。详见 `reports/verification_report.md`。
- **所有阈值仍为 10_Verification 草案数值，标注 `draft — pending human sign-off`；最终通过标准待人工签核。**
- 人工介入就绪：`python scripts\human_check.py`（H01–H14 一键门禁/预检，含真实加载 `pcw_protocol.dll` 验证 C ABI、`serve --tcp` 真实套接字与 REPL 冒烟）全部 PASS；`python -m pcwtools repl` 提供交互式人工控制台；`scenario.commands` 脚本输入在 `run`/`record` 中按 tick 应用并进入录制/回放。

### 边界与待办（人工）
- 渲染/表现层（07）：`pcw-render-host` 仍为只读数据流占位；第一次飞行 3D 渲染/表现层已由 AI 以 Python（`pcw_ui/`）实现并经自动化冒烟/截图验证，归属修订见 `12_OpenItems.md`；后续更复杂渲染能力（行星尺度、复杂网格、大量粒子）仍可迭代或替换 `SceneView` 后端。
- 「第一次飞行」验收：自动冒烟与 UI 冒烟已通过；**人工交互剧本（`HUMAN_TEST_GUIDE.md` 第 4A 节）待人工执行与签核**，已知限制见 README 首飞章节。
- 阈值签核与是否收紧（10）、12 中其余待定义项（FFRE、人数上限、网络环境等）。
- 多人同步（08）目前为库级权威状态机 + 单元测试，未接入独立网络传输层。
- 协议 `source` 字段为自报，本地 IPC 信任；对外暴露前需加认证层。