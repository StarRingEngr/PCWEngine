# 12 开放项

## 待定义
- FFRE 确切定义与模型深度。
- NTP/Z-pinch 参数化 vs 多物理耦合的边界。
- 精度验收阈值具体数值。
- 最大活跃实体/零件数上限确认。
- 多人人数上限与网络环境确认。
- 绝对参考系默认选型。
- 协议向后兼容策略细节。
- 插件进程隔离级别。
- 开源/许可证/mod 需求。

## 决策记录
（AI 或人工偏离文档时在此记录：日期、决策、影响、替代方案）

| 日期 | 决策 | 理由 / 影响 | 替代方案（未采用） |
|------|------|-------------|--------------------|
| 2026-12-28 | 参考系为**平移惯性系**（无参考系旋转，相对姿态恒等），行星自转仅通过 `rotation_rate` 作用于大气/海洋/地面表面速度 | 03 文档原设想未明确旋转；实现更简单且 B4 可做到零跳变；影响：姿态/轨道面不随行星自转进动，后续需要旋转参考系时须升状态/协议版本 | 完整旋转参考系（需额外科氏/离心项与姿态耦合，暂不实现） |
| 2026-12-28 | **单线程固定归约顺序**：域顺序 propulsion→orbit→atmosphere→ocean→ground→thermal→structure，实体用 `BTreeMap` 固定顺序，每域按整数 `step_ticks` 步进，`dt = step_ticks·dt_core` | 保证跨平台/跨运行确定性（B6/B7 哈希一致）；影响：未利用多核，性能依赖单核与实时降倍率；09 预算目前仅按 B8 场景度量 | 确定性并行归约（排序后分块 + 固定合并，留待性能需要时引入） |
| 2026-12-28 | **算子分裂顺序固定**：推进（更新质量/推力负载）→ 轨道/大气/海洋/地面（更新位置速度）→ 热（双节点温度）→ 结构（RCS 力矩、关节载荷、解体与 debris 分出）；Sutton-Graves 热流写入诊断 | 各域读取上游域本 tick 结果，顺序写入 02/04 附录与 `simulation.rs`；影响：大 dt 下分裂误差随域精度降级，但步长序列不随墙钟时间倍率改变（B6 验证） | 全耦合隐式积分（成本高，超出业余级定位） |
| 2026-12-28 | 验收阈值按 10 草案数值落盘，全部标注 `DRAFT — pending human sign-off`；AI 实测 8/8 通过但不擅自收紧或改写阈值 | 签核权属于人工；报告同时给出实测值与草案阈值，便于人工决定是否收紧（见 10 实现附录） | 由 AI 自行收紧阈值（越权，不采用） |
| 2026-12-28 | **FFRE 仅告警占位**：`EngineKind::Ffre` 不产生推力/物理效应，仅发出告警事件 | FFRE 定义未定（见上“待定义”）；防止误用假模型；影响：FFRE 部件目前无推进能力 | 猜测性裂变模型（无依据，不采用） |
| 2026-12-28 | NTP / Z-pinch 采用**参数化推力/Isp 模型**（与化学/电推进共用 `EngineKind` 参数化实现），未做多物理耦合 | 满足 04“参数化 vs 多物理耦合边界待定”的当前阶段；后续可替换为专用域模型 | 多物理耦合（中子学/电磁学，超出范围） |
| 2026-12-28 | `pcw-render-host` 为**只读占位 crate**：仅消费 FullSnapshot/DeltaSnapshot/事件、做表现层插值（nlerp）与调试覆盖数据，无 GPU/窗口/相机脚本 | 07 渲染层归人工主攻；先把数据流与“核心不插值、渲染不回写”边界固化；已有 2 个单元测试验证插值不改核心 | 在核心内实现渲染（违反 07 定位） |
| 2026-12-28 | **内存度量方式**：Windows `GetProcessMemoryInfo.PeakWorkingSetSize`（Linux `/proc/self/status` VmHWM），度量对象为整个验证进程；B8 场景 1000 实体 × 3 零件、1000 tick、history 24 帧 | 标准库外仅加 windows-sys 0.59 小依赖；不引入逐场景独立进程峰值测量；实测 204.87 MiB，距 4096 MiB 余量充足 | 每场景独立进程 + Job Object 峰值统计（更精确，后续可加） |
| 2026-12-28 | **录制仅允许从 tick 0 开始**（`RecordStart` 在 tick≠0 拒绝）；流控命令（Step/Pause/Resume/SetTimeScale/RecordStart/RecordStop/Replay/GrantPermission）不进入录制命令表；每条 `RecordedCommand` 附带当时 `permissions` 快照与来源；回放逐 tick 比较 state/events 哈希 | 保证 `Recording.scenario` + 初始权限 + 检查点可完整复现；命令执行前权限快照确保回放不依赖当前权限；B7 验证 5001 检查点全一致 | 中途开始录制（需保存完整快照与权限历史，复杂化格式） |
| 2026-12-28 | **`Configure` 仅 tick 0 允许**；`LoadScenario` 需 `config` 且录制中拒绝；`GrantPermission` 仅 `human*`/`scenario*` 来源且**不受 `config` 前置权限限制**；AI 默认权限 `read_only + control`，拒绝写审计；`Step` 显式 tick 预算，暂停时仍可执行 | 防止 AI 自授权与运行中改步长破坏确定性；人类成为唯一授权源；审计可追溯 | 允许人类来源也走普通权限校验（会导致全新会话无法首次授权，已否决） |
| 2026-12-28 | 协议主版本固定 `pcw/1`（`protocol_version=1`）；未知 op/command/query 变体返回结构化 `unsupported_operation` 且不改变状态；C ABI 作为薄绑定仅导出 `pcw_protocol_version/name/create/destroy/request/drain_events/last_error/string_free` | 06 兼容策略落地；C ABI 供外部验证工具，避免在核心里嵌入 CLR/Python | 动态版本协商多版本并存（初版不需要） |
| 2026-12-28 | **B2 参考解复用 `pcw-core::integrator::dopri5_integrate`**（rtol 1e-11/atol 1e-9，分段 0.25 s + 二分到 r=R_EARTH） | 避免引入外部 ODE 工具；共享积分器实现可能掩盖缺陷，属残余风险；核心用独立 RK4 固定步长 dt=0.02 s 已给出 2.27e-5 相对偏差 | 独立参考工具复核（建议人工签核前做一次） |
| 2026-12-28 | `pcw-headless serve --tcp` 仅承载 AI/控制协议 `pcw/1`（每连接独立会话，顺序服务）；多人同步 `pcw-core::sync` 目前为库级权威状态机 + 单元测试，**尚未接网络传输层** | 初版聚焦无头核心与协议；08 的 8–16 人/网络环境仍未确认 | 立即实现多人网络会话（依赖人数/网络决策，待定） |
| 2026-12-28 | 验证用场景参数固化在 `crates/pcw-verify/src/scenarios.rs` 并由 `export-scenarios` 导出 10 个 JSON 到 `scenarios/`；`pcw-verify` 依赖 `windows-sys 0.59` 仅用于峰值工作集查询 | 报告可复现、场景可审阅；修改阈值/场景参数需重跑并更新签核记录 | 运行时读外部场景文件（当前 B1–B8 用内置参数以便独立复现） |
| 2026-12-28 | `scenario.commands`（tick 索引脚本输入）由 `pcw-headless run/record` 按 tick 经正常命令总线应用（受审计、录制激活时写入 `Recording.commands`，故 replay 自动复现）；`serve`/REPL 不自动执行场景脚本，由操作者通过协议控制 | 无头离线运行可复现带自动驾驶脚本的场景（`rocket_assembly_launch` 在 tick 0 满推力、tick 600 关机，700 tick 生成 2 条录制命令，回放 21 检查点一致）；交互式会话保持人工/AI 完全控制，避免脚本在人工刚输入后被覆盖。此前 `scenario.commands` 字段被忽略（场景不会起飞），本次补齐 | 在 `Simulation::new` 自动应用脚本（会与 replay 的录制命令重复执行，且剥夺交互会话控制权，已否决） |
| 2026-12-28 | 人工介入入口固化为：`scripts/human_check.py`（H01–H14 一键预检，含 `cargo test`、`verify`、场景导出、run/record/replay、serve 脚本、EngineClient 权限流、ctypes 加载 C ABI 动态库、REPL 管道冒烟、`serve --tcp` 真实套接字往返）+ `tools/pcwtools repl`（交互式人工控制台）+ `HUMAN_TEST_GUIDE.md` + `reports/human_check_report.md` / `human_signoff_template.md` | 人工在 10–30 分钟内可复核全部自动化结论并亲手操作；C ABI 经实际动态库加载验证（而非仅编译通过）；签核模板每次预检刷新但**不覆盖**人工填写的 `reports/human_signoff.md` | 仅提供静态文档与日志（不可交互、无法暴露人工测试问题，已否决） |
| 2026-12-28 | **渲染前全部自动化测试纳入 CI 门禁**：新增 `.github/workflows/ci.yml`（push main/master、PR、手动触发；windows-latest + ubuntu-latest 矩阵；`cargo build --release --workspace --locked` → `python scripts/human_check.py` H01–H14 → 上传 `reports/` 工件），并在 `crates/pcw-verify/tests/scenarios.rs` 新增 15 项跨域/边界/交互/同步集成测试（总 `cargo test` 40 项） | 落实“在有可视化、渲染层和人工可交互操作逻辑前全由 CI 进行测试”：场景确定性、脚本命令、交互起飞/关机、海洋/地面/热/结构/FFRE/轨道积分器、快照/增量/历史、事件查询、多人同步、TCP 传输、C ABI、REPL 冒烟全部自动回归；本地与 CI 复用同一脚本，CI 绿灯作为进入 M5 前置条件 | 仅在本地手工跑测试或为渲染层预建 CI（不能阻止核心回归，且违背先测核心再上表现层的顺序，不采用） |
| 2026-12-28 | 修复**地面漫游牵引被摩擦抵消**：`ground.rs` 在驱动状态（throttle>0 且 drive_accel>0）不再对重力产生的每 tick 法向冲量施加库仑摩擦；`ground_rover` 场景将车头姿态绕 Y 旋转 −90° 使车体 +X 指向地表切向（+Z） | 原实现每个 tick 重力带来 −g·dt 法向速度，摩擦冲量 μ·g·dt=0.245 m/s 大于牵引增量 0.075 m/s，漫游车 20 s 仅移动 1.5 m；修复后切向加速正常（约 300 m/20 s）且不破坏其余场景/哈希 | 仅调大场景 `drive_accel` 掩盖模型缺陷（保留错误物理，不采用） |
| 2026-12-28 | **第一次飞行 3D UI 技术栈：Python 3.12（`py` → `D:\app\Python312\python.exe`）+ PySide6 6.12.1 + Qt Quick 3D（QtQuick3D）**；QQuickView 承载 3D 视口与 QML 中文 HUD/面板，不引入 Node/Web 前端，不依赖外网资源；依赖仅 `requirements.txt`（PySide6==6.12.1、pytest==9.2.0） | 本机 Direct3D11 + NVIDIA RTX 3050 Laptop / Intel Iris Xe 上 QtQuick3D 探针与正式窗口均可用；Python UI 是只读消费者 + 操作端，只通过 `pcw-headless serve` 的 `pcw/1` 消费快照/查询/事件、发送 `Step/SendInput/Pause/SetTimeScale` 等合法命令，协议 `source` 固定 `human:pcw_ui`；UI 不实现物理、不推算物理量冒充遥测、不回写物理状态 | Node/Web 前端（需额外运行时且用户明确排除）；Panda3D / PySide6+VTK 后备（仅当 QtQuick3D 不可用时启用，本次探针已通过） |
| 2026-12-28 | **渲染/表现层由 AI 以 Python 实现，修订 07 中“人工主攻渲染层”的归属说明**：新增顶层包 `pcw_ui/`，分层为 `engine`（pcw/1 子进程 + 后台线程 + 实时时钟驱动 + 重置）/ `model`（纯 Python `PartCatalog`、`AssemblyDocument`、`PartPlacement`、视觉映射）/ `render`（`SceneView` 抽象、QtQuick3D 实现、`coordinates.py` 单点物理→渲染、Juno 风格相机、射线拾取）/ `ui`（QML + Python 控制器，不直接接触协议）；`crates/pcw-render-host` 仍是只读占位 crate 不废弃 | 满足本期“真正的 3D Demo、最小可用、可验证、可复现”和人工介入测试；`SceneView`/`RenderSnapshot` 边界保持视口后端可替换（未来行星尺度/复杂网格/大量粒子可替换后端而不波及 ui/engine/model）；渲染完全数据驱动（场景由 `AssemblyDocument + PartCatalog` 生成，未知 def 有通用盒形兜底，零件视觉形状映射独立于核心物理目录）；后续更复杂渲染仍可由人工迭代或替换后端 | 继续只由人工主攻渲染（与本期授权交付范围冲突）；把渲染写进 Rust 核心/`pcw-render-host`（违反核心不含渲染与 `pcw-render-host` 只读占位定位） |
| 2026-12-28 | **Rust 核心只读增量扩展（向后兼容）**：新增 `Query::PartCatalog`（`part_catalog`，返回 `{"catalog":"builtin","count":13,"parts":[PartDef...]}`）、`hello.capabilities` 增加 `query:part_catalog`；`Derived` 增加 `engine_active`、`thrust_n`、`mass_flow_kg_s`、`thrust_to_weight`（`g0=9.80665`）、`vertical_speed_m_s`、`horizontal_speed_m_s`；`Diagnostics` 追加 `thrust_n/mass_flow_kg_s/engine_active`（`#[serde(default)]`，不参与 `state_hash`/快照） | 让 UI 从核心获得零件事实与“当前推力/质量流率/引擎是否工作/垂直速度/TWR”等只读遥测，禁止 Python 公式替代；未改变既有命令/查询语义、物理模型、零件参数、10_Verification 阈值与确定性；已补 `crates/pcw-protocol/tests/protocol.rs::part_catalog_and_propulsion_derived_readonly_fields` 并更新 06 实现附录；`cargo test --workspace` 41 项全过 | 在 Python 侧复制零件表/用公式推算推力（违反“核心唯一事实来源”，不采用）；修改既有 Derived 字段语义（破坏兼容，不采用） |
| 2026-12-28 | **新增 `scenarios/rocket_first_flight.json`**：仅 3 个零件直立装配（`capsule_mk1` pos(0,0,0) parent null → `fuel_tank_small` pos(0,0,2.6) parent 0 → `engine_chem_m` pos(0,0,3.8) parent 1）；沿用 `rocket_assembly_launch.json` 的 Earth 帧、发射台位置、姿态四元数、domains、`contact_radius` 等配置；不写 `scenario.commands`（交互式飞行由人控制） | 数据自证：湿重 3060 kg、真空推力 60 kN、TWR≈2.0；无界面自动冒烟 600 tick（30 s）末高度 4986.2 m、速度 351.84 m/s、质量 2527.97 kg、推进剂 607.97 kg（消耗 532.03 kg，与 Isp=345 s 理论值 532.03 kg 相对误差 4.7e-14），节流归零后推力/流率归零且速度下降；未修改任何零件参数或物理模型 | 复用 `rocket_assembly_launch.json`（含脚本 commands 且为多件构型，不满足“人工控制 + 三件”要求） |
| 2026-12-28 | **表现层坐标与发射台视觉偏差**：渲染采用以发射台为原点的本地切平面（+Y 向上、米制），物理坐标（约 6.37e6 m）在 `pcw_ui/render/coordinates.py` 用双精度减去原点并旋转后再交给 GPU；因实体的 COM 静止高度为 2.0 m、发动机钟底位于 COM 下方 3.26 m（本地坐标 y≈−1.26 m），发射台混凝土台面视觉上抬到 y=−1.27 m（地形顶面 y=−2.77 m，14×14 m 台面留 2.2×2.2 m 火焰槽），使三件式火箭与喷管完整可见 | 仅表现层几何布置，不改变物理位置/状态/遥测（HUD 高度仍为引擎 `altitude_m`）；喷管位于台面上方约 1 cm，尾焰指向火焰槽；发射台/地形颜色、塔架等纯视觉资产不影响核心；`coordinates.py` 注释与 README 记录坐标约定 | 渲染物理地面 y=0 并让发动机沉入地下（三件不可见，不满足验收）；给火箭/实体加视觉偏移冒充物理高度（违反只读遥测，不采用） |
| 2026-12-28 | **第一次飞行的实测证据与测试固化**：无界面自动冒烟 `py -m pcw_ui.smoke --report reports\first_flight\auto_smoke.json`；UI 冒烟 `py -m pcw_ui --ui-smoke --screenshot ...`（窗口可见、握手成功、3 个零件节点、截图成功）；脚本化人工路径证据 `py -m pcw_ui --evidence-dir reports\first_flight`（发射前/上升/选中零件/熄火/遥测特写截图、`measurements.md`、`evidence.json`）；`py -m pytest pcw_ui/tests` 覆盖模型/坐标/相机/拾取/自动冒烟/时钟驱动/UI 冒烟 | 满足“人工可介入测试”和可复现证据；实测帧率（窗口内容 1440×844@DPR1.25，1× 实时）空闲约 47–57 FPS、点火上升约 43–64 FPS；重置后新会话 generation 1、tick≤6、质量 3060 kg、推进剂 1140 kg、引擎关机，可复现 | 只提供一次性截图/手工记录（不可重复验证，不采用） |

### 后续路线（本期不实现，仅定义边界）
以下能力只定义架构边界，避免本期实现阻塞未来 Juno 式高自由度装配与飞行：
- **装配编辑命令（VAB 编辑器）**：编辑只发生在 `pcw_ui/model/AssemblyDocument`（零件增删改、序列化为场景 JSON），启动/重置时写入临时场景交给新的 `pcw-headless serve` 会话；引擎会话不感知编辑细节，UI 不直接改物理状态。
- **挂点/旋转/对称**：在 `PartPlacement`/`AssemblyDocument` 层扩展附着点、局部旋转、对称复制与撤销/重做栈；吸附与 Gizmo 属于未来编辑器表现层，需在 `SceneView` 上增加编辑态交互接口而不改 `engine/`。
- **分级/分离**：未来由核心 `Builder`/`Structure` 域建模（现有 `decoupler` 仅目录件）；UI 只发送核心定义的合法命令并通过 Derived/Events 消费结果，不在前端推算分离物理。
- **轨道地图**：独立 2D/3D 地图视图，消费核心 `orbital_elements`/frames 只读数据；不放进主 View3D 相机栈，不改变本地切平面渲染坐标约定。
- **相机脚本**：在 `pcw_ui/render/camera.py` 上扩展脚本/时间线控制（关键帧、模式切换），脚本只驱动相机姿态，不接触物理与遥测。
- **录制回放**：复用核心现有 `RecordStart/RecordStop/Replay` 协议命令与 `PCWRecording/1`；UI 仅提供录制/回放控制面板与状态展示，不实现独立物理回放。

> 仍未决的开放项见上方“待定义”列表；其中协议兼容策略细节、精度阈值数值已有实现草案，但签核与最终数值仍待人工确认。