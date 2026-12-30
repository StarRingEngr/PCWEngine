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
- ~~多发动机聚合语义与 `craft_analysis` 扩展~~（v2 已实现：多发动机独立状态/推力求和/共享资源分摊/`Derived.engines[]`/逐级 `CraftAnalysis.stages[]`；多级独立质量分配仍待多刚体分离）。
- 分级/分离与多刚体/连接图进入物理域的接口与数据模型（v2 已有 `stage_plan` 状态机与 `jettison` 显式降级；多刚体物理分离仍是下一轮最高优先项）。
- 零件旋转/挂点/程序化缩放进入刚体惯量与气动的边界（v2 仅平移模型，旋转保留数据并行告警）。
- `Eva`/`Parachute` 主动物理与乘员/伞降模型（v2 已实现伞阻力作用于质心与 deployed 状态；乘员活动/伞绳摆动/多体归属未做）。
- RCS 推进剂消耗与反作用轮独立建模（v2 为无消耗等效力矩源）；地球自转/共转参考系统一（v2 编译场景 `rotation_rate=0` 简化）。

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
| 2026-12-28 | **自研原生载具格式 `pcw.craft/1` + `tools/pcwformats` 工具链确立**：`pcw.craft/1` 包（`craft` 清单 + 内嵌可运行 `scenario`）是核心/UI/未来编辑器的共同事实来源；`tools/pcwformats`（纯 Python 标准库：`schema.py`、`__main__.py`、`benchmark.py`）提供 `load_craft/compile_jno_xml/export_jno_xml/validate_package/inspect/coverage`；JNO XML 仅位于 `tools/pcwformats/jno/` 临时适配器，`pcw-core` 不含外部类型名；核心只读增量扩展 5 个原生 `PartDef`（`capsule_mk2`/`fuel_tank_medium`/`engine_chem_m2`/`parachute_canister`/`crew_member`，`part_catalog` 共 18 项）、`PartPlacement.overrides`（`serde(default)` 的 dry_mass/size/resources/engine 覆盖，旧场景不变）、`Query::CraftAnalysis`（`craft_analysis`，字段固定）与 `Derived.clearance_m = altitude_m − contact_radius`；`hello.capabilities` 增加 `query:craft_analysis` | 落实“自研优先、JNO 只是导入桥”：`pcw.craft/1` 与 `PartPlacement.overrides` 为程序化零件/未来 VAB 提供通用原生能力（非 JNO 专用字段）；核心只读且向后兼容，不改物理模型/既有命令语义/10_Verification 阈值；新增 Rust 单测与协议测试通过，`docs/JNO_BRIDGE.md`、`05_Builder_DataModel.md`、`01_Architecture.md`、`06_AIAgent_Protocol.md` 已更新 | 直接以 JNO XML/partType 作为核心模型（会让外部格式主导长期架构，否决）；在 Python 侧复制物理/零件参数（违反核心唯一事实来源，否决） |
| 2026-12-28 | **`__new__.xml` 质量/推进标定与降级决策**：JNO 质量原始单位按 0.1 t = 100 kg（`Body/ RocketEngine/ ScalablePod.mass ×100`）；`FuelTank@capacity/@fuel` 按升 ×0.70 kg/L（默认/LOX/RP1）换算；`__new__` 得干重 **2504.859 kg**（CommandPod4 601.725 + Parachute1 446.769 + Fuselage1 551.359 + RocketEngine1 788.880 + Eva 116.126）、推进剂/容量 **9458.425 kg**、湿重 **11963.284 kg**；`RocketEngine1` 无权威推力，采用基准标定 `engine_chem_m2` 真空推力 **156000 N**、Isp **253 s**（公开 Mage Engine 约 265 kN/253 s 仅作敏感性对照，265 kN 对应 TWR 2.26 超出 1.2–1.5 目标），TWR **1.3297**、理想 Δv **3879.4 m/s**；`Parachute1` → `parachute_canister`（被动质量+外观，无开伞物理）、`Eva` → `crew_member`（`render=false`、`crew=1`、被动质量，无 EVA）；3 个 `Body` 合并为 1 vessel，`stages`/连接保留数据但分级/分离未模拟；`contact_radius_m=5.72354427`（质心到最低视觉盒），场景实体置于 `R_EARTH + contact_radius_m`，待发 `clearance_m≈0`；上述降级全部写入 `craft.warnings`（`multi_body_merged`/`parachute_passive`/`crew_member_passive`/`engine_performance_estimated`/`staging_not_simulated`） | 未改核心重力/物理常数，标定后 30 s 实测高度 5.72→**1801.76 m**（上升 1796.03 m）、速度 131.22 m/s、质量 11963.28→10077.01 kg、推进剂 9458.43→7572.15 kg（消耗 1886.27 kg 与 Isp=253 s 理论一致）、点火/离台/关机事件与节流归零推力=0 全部通过（`reports/core/benchmark.{md,json}`）；多发动机限制下 `craft_analysis.engine_count` 诚实报告 1 | 直接用公开 265 kN 导致 TWR≈2.26（偏离基准目标，否决）；修改核心重力/放大推力/改物理常数（禁止，否决）；伪造 Eva/降落伞主动物理（本期非目标，否决） |
| 2026-12-28 | **JNO 桥接覆盖度与往返导出策略**：只读扫描用户 `CraftDesigns` 语料，**205/205 解析编译成功、0 失败**（`xmlVersion` 15/12/14/2/4/8 分布），共 13659 零件，映射原生功能件 **5004**、占位 `truss` **8655**，69 种 partType（15 支持族、54 占位）；支持 `CommandPod*/CommandDisc1/CommandChip1/Cockpit1`→`capsule_mk2`、`Fuselage1`→`fuel_tank_medium`、`RocketEngine1/Engine1/Engine2`→`engine_chem_m2`、`Parachute*`→`parachute_canister`、`Eva/Eva-*`→`crew_member`，其余（翼面/RCS/旋转/起落架/机身结构/电力/武器等）→被动 `truss` 并带类别化原因 warning；导出仅对未修改的 `kind=="jno-xml"` 且 `source_meta.raw_xml` 存在、`import_fingerprint` 匹配的包原样回写，修改过的包/原生包/无原 XML 抛 `PcwFormatError`，目标路径含 `CraftDesigns`（不分大小写）拒绝写入；夹具 `fixtures/jno/__new__.xml` 原样副本 + `fixtures/crafts/new.pcwcraft.json` + `scenarios/new_benchmark.scenario.json` + `docs/JNO_BRIDGE.md` | 保障“任何语料文件不崩溃、降级可审计”，`reports/core/coverage.{md,json}` 给出每文件 warnings 明细与聚合；原存档目录未被写入/修改；往返导出经字节一致与重导入等价测试；覆盖度暴露占位占比高（气动/机械/电力等），为后续原生零件优先级提供依据 | 让未知 partType 直接丢弃或报错终止（会无法解析大量真实存档，否决）；允许对已编辑文档静默回写丢失字段（禁止，否决）；导出默认写入 CraftDesigns（会覆盖用户存档，禁止） |
| 2026-12-28 | **外部适配器退出策略**：JNO 适配器、夹具、桥接文档与报告相互隔离；未来原生 VAB/载具库成熟后整体移除 `tools/pcwformats/jno/` 与 JNO 夹具即可，核心、`pcw.craft/1`、原生场景与 UI 不依赖适配器；当继续使用外部编辑器时，`RocketEngine1` 推力/Isp 与干重分摊仍属估算，需在原生编辑器或权威数据源确认后更新标定表 | 保证自研原生格式长期演进不被临时桥接绑定；移除边界清晰（`schema.py`/公共 API/核心均无 JNO 概念） | 把 JNO 字段写入核心 schema 或继续无限期维护双向兼容（会让临时桥接主导架构，否决） |

### 后续路线（本期不实现，仅定义边界）
以下能力只定义架构边界，避免本期实现阻塞未来 Juno 式高自由度装配与飞行：
- **装配编辑命令（VAB 编辑器）**：编辑只发生在 `pcw_ui/model/AssemblyDocument`（零件增删改、序列化为场景 JSON），启动/重置时写入临时场景交给新的 `pcw-headless serve` 会话；引擎会话不感知编辑细节，UI 不直接改物理状态。
- **挂点/旋转/对称**：在 `PartPlacement`/`AssemblyDocument` 层扩展附着点、局部旋转、对称复制与撤销/重做栈；吸附与 Gizmo 属于未来编辑器表现层，需在 `SceneView` 上增加编辑态交互接口而不改 `engine/`。
- **分级/分离**：未来由核心 `Builder`/`Structure` 域建模（现有 `decoupler` 仅目录件）；UI 只发送核心定义的合法命令并通过 Derived/Events 消费结果，不在前端推算分离物理。
- **轨道地图**：独立 2D/3D 地图视图，消费核心 `orbital_elements`/frames 只读数据；不放进主 View3D 相机栈，不改变本地切平面渲染坐标约定。
- **相机脚本**：在 `pcw_ui/render/camera.py` 上扩展脚本/时间线控制（关键帧、模式切换），脚本只驱动相机姿态，不接触物理与遥测。
- **录制回放**：复用核心现有 `RecordStart/RecordStop/Replay` 协议命令与 `PCWRecording/1`；UI 仅提供录制/回放控制面板与状态展示，不实现独立物理回放。

| 2026-12-28 | **v2 原生五件物理自洽参数（取代 v1 标定）**：`capsule_mk2` 干重 950 kg（仅 power 3.6 MJ 无质量资源、无推进剂）、`crew_member` 80 kg `render=false`、`parachute_canister` 65 kg + 60 m²/Cd 1.4、`fuel_tank_medium` 420 kg + 6400 kg `kerolox`、`engine_chem_m2` 560 kg / 130 kN / 290 s / `kerolox` / γ=1.2 / 面积比 8 / Pc=4.320826 MPa / `nozzle_exit_radius_m=0.17` / `design_altitude_m=2800` / 最小节流 0.4 / 摆管 ±8°；`__new__` 重编译为无 per-instance overrides（fills [1,0,1,0,0]，湿重 8475 kg、干重 2075 kg、推进剂 6400 kg），海平面推力 120800.50 N、海平面 Isp 269.48 s、TWR 1.4535（g0=9.80665）、真空 Δv 4001.86 m/s、满推力燃烧 140.01 s；`r_exit=0.17 m` 是唯一与 130 kN/290 s/TWR 1.45–1.55 同时自洽的连续近似（任务书建议 0.45–0.60 m 会导致海平面仅剩约 34 kN，无法起飞），在目录/协议/向 UI 真实暴露且不写死 0.55 | 满足物理自洽且不改核心 g0/验证阈值；基准 30 s 高度 1833.30 m、速度 108.45 m/s、质量 7108.08 kg、47 项检查全 PASS；`reports/core/benchmark.md` 与 `engine_nozzle.md` 可追溯；`CraftAnalysis`/`Derived` 共用 `domain/propulsion.rs` 同一喷口函数 | 使用 r=0.45–0.60 m 并接受 TWR≈0.4 无法起飞（违反验收）；放大推力/改重力/关闭喷口损失（伪造物理，禁止） |
| 2026-12-28 | **v2 多发动机 + Stage 状态机 + 降落伞**：一个载具任意多 `engine` 独立 state/active/摆角/thrust/mdot，共享资源按各 mdot 分摊扣减；有 `stage_plan` 时发动机初始 inactive 且需 `activate_next_stage` 顺序执行 ignite/shutdown/deploy，`jettison` 预留为 `StageActionSkipped`（`skipped_actions+1`，绝不伪造分离）；计划完成后重复调用 `changed:false,completed:true` 不发事件；无计划旧场景 `activate_next_stage` 为 legacy no-op；伞 `F_d=0.5ρv²CdA` 作用于 COM（本轮不建模伞绳/摆动/多刚体归属），落地保持 deployed，重置恢复；`StageActivated/EngineIgnition/EngineCutoff/ParachuteDeployed/StagePlanCompleted/StageActionSkipped` 全部纳入录制/回放/事件哈希 | 满足 §5/§7 与 Stage 0/1 验收；实测 Stage0 点火离台、Stage1 关机+开伞 1 s 垂速由 94.18 降至 52.52 m/s；Stage 执行后在命令返回前刷新 `Derived`/诊断，UI 无需额外 tick | 立即实现多刚体分离（超出 v2 范围且需结构/连接图重构，列入下轮）；将 jettison no-op 伪装为成功分离（禁止） |
| 2026-12-28 | **v2 飞控与气动（新模型仅对 `flight_control`/`aero_model="full"` 场景启用）**：PD+I（`Kp=I·ωn²`、`Kd=2ζωnI`、τ_des=Kp·e+Ki∫e−Kd·ω，误差先限幅 30°、地面锁定/饱和/误差超限不积分）由 TVC（逐发 max ±8°/20°/s/0.08 s、按推力权限分配、归零推力无权限）+ RCS（`{12000,12000,4000} N·m`、0.08 s、三轴饱和标志）执行；刚体 `Iω̇+ω×(Iω)=τ`，惯量按当前质量/资源分布更新；气动按逐件几何 CP/参考面积/法向力/轴向阻力在 CP 施加力矩并加随动压阻尼，真空趋零；`Earth_FRAME.rotation_rate` 在编译场景置 0 以兼容旧地面/大气状态速度语义，避免 `aero_model=full` 发射台假相对风（~464 m/s 与 ~381 m/s² 假横载） | 5 km 目标 az90/el60 40 s 实测误差 30°限幅初值→T+30s 0.67°→T+40s 0.93°，max gimbal 6.12°，gimbal sat 7/800 tick、rcs sat 6/800 tick，攻角 -14°→+9°，CP z 0.907→1.039 m，气动力矩由 TVC 对消；无积分 PD 曾漂移到 +14° 所以加入两组 config 字段（`integral_time_constant_s=2.0`、`integral_limit_rad_s=0.8`，serde 默认、可省略，已在 06 记录）；双发对称测试推力求和/共享资源/反对称摆管 yaw 力偶均通过 | 改物理常数/关闭气动力矩/硬编码配平（禁止）；用完整旋转地球共转帧统一（需同时重构 ground/atmosphere/状态速度，超出本轮，列入下轮） |
| 2026-12-28 | **v2 多级分析规则与喷口可观察量约定**：无多刚体分离时，`CraftAnalysis.stages[]` 全部推进剂/推力/Isp/TWR/Δv/burn_time 归最早点火级，后续级 propellant=0/engine_count=0/性能 0、质量用整箭干重/湿重；`twr_sea_level` 用 g0=9.80665，`environment.surface_gravity_m_s2=μ/r²≈9.82025` 分别标注；`Derived.engines[].exit_velocity_m_s` 对喷嘴引擎是 `v_e=(F_vac−p_eAe)/mdot=2699.1587`，旧无喷嘴引擎退化为 `isp_vac·g0`；`thrust_n` 一律为环境压力下推力；`ambient_pressure_pa` 为 COM 处压力（发射台≈101267 Pa，超顶层=0.0 非 null）；`PartCatalog` 仅 5 原生件带只读 `property_schema`，`PartDef.nozzle_exit_radius_m` 顶层暴露 | UI 只需读取 `Derived`/`PartCatalog`/`CraftAnalysis` 即可区分过膨胀/设计/欠膨胀、渲染尾焰/摆角/伞，无需自行推导公式；避免旧 `isp*g0` 误导 UI 与报告 | 在不同模块各写一套喷嘴/环境公式（会分叉，禁止）；把 `exit_velocity` 定义成有效排气速度造成名称歧义（已在 06 明确区分） |

### v2 已知限制与下一轮路线（明确未完成项）
- **多刚体物理分离（最高优先）**：`jettison` 仅发 `StageActionSkipped` 并计数，不删除/不分离零件与实体；下一轮需在核心 `Assembly`/`Structure` 引入部件连接/分离器与
  `Entity` 分裂（mass/inertia/resource/engine/parachute/stage_plan 随子装配迁移）、新事件（如 `StageSeparated`）、`source_meta.bodies` 映射、
  分离冲量/碰撞/伞只跟随所属实体；须版本化扩展协议并保持当前单刚体行为兼容。
- **多级质量/Δv 分配**：当前后续级不独立计算干重/推进剂/Δv；待物理分离落地后按级推进剂存量/耗尽顺序与结构质量重新定义（需明确同级多发动机/交叉供油规则）。
- **RCS 推进剂与反作用轮**：当前 RCS/反作用轮为无推进剂消耗的等效力矩源（`rcs_torque_nm`），未区分冷气推进剂/飞轮饱和/充放电；后续增加 RCS 资源消耗、
  最小脉冲宽度、飞轮角动量状态与饱和恢复。TVC 已按发动机推力权限与饱和工作。
- **地球自转/共转参考系**：v2 编译场景 `rotation_rate=0.0` 为兼容旧 `ground/atmosphere` 把状态速度当地固零速的简化；下轮需统一
  `v_atm = v_state − ω×r` 与地面共转语义，恢复真实地球自转且不引入发射台假风/假横载，并评估对轨道/再入/科氏项的影响与确定性哈希。
- **气动近似**：逐件 CP/法向力/阻尼为线性/保守工程模型，未做跨声速/激波/分离/失速/尾翼遮挡/多体干扰；逐件 `PartDef` 气动字段仅原生五件与默认保守值，
  其他零件按尺寸/role 估计；CP 随质量/姿态变化但未做燃料晃动。气动/飞控调参基于默认五件验证，极端构型可能权限不足，需后续自动裕度检查。
- **降落伞细节**：一体质心阻力，未建伞绳/充气时间/摆动/伞舱局部力系；未来多刚体分离后伞归属子实体并可在伞舱位置施力。
- **原生编辑器/参数化**：`PartPlacement` 旋转仅保留数据不参与惯量/气动；`overrides` 仅旧兼容；挂点/连接约束/程序化缩放/自定义网格/多推进剂种类/热-结构耦合仍在路线图。
- **UI 对接说明**：UI 只读消费 `PartCatalog`（含 `property_schema`/`nozzle_exit_radius_m`）、`CraftAnalysis`、`Derived`（v2 字段）、`StagePlan` 与事件；
  发送 `SetAttitudeTarget`/`SendInput`/`ActivateNextStage` 等合法命令；不得自行推导喷口压比/摆角/伞力/分级状态。`scenarios/new_benchmark.scenario.json`
  已带 `flight_control` 与 `stage_plan`，旧三段式 `rocket_first_flight.json` 未启用新飞控/阶段计划保持旧行为。`pcw_ui/**` 与 UI 文档/报告本轮未修改。

> 仍未决的开放项见上方“待定义”列表；其中协议兼容策略细节、精度阈值数值已有实现草案，但签核与最终数值仍待人工确认。
> v1 决策记录（多发动机限制、JNO 质量/推力标定、旧五件参数）已被上方 v2 决策取代，保留作历史审计。
---

## v3 已知限制、取舍与下一轮路线（2026-12-29）

### 实现取舍（已实测并记录）
- **采样碰撞几何**：采用每零件 27 点采样接触而非解析凸体/连续碰撞检测（CCD）；20 Hz、dt=0.05 s 下
  60 m/s 撞击穿透约 1.4–3 m 后才被位置修正拉回（首 tick 接触事件仍真实记录最大穿透/法向冲量，
  随后残骸落稳 clearance=-0.002 m）。极高速度（>100 m/s）或极薄零件可能穿过采样点，下一轮可加
  子步/连续碰撞或凸包 GJK。
- **位置修正与 slop**：`position_correction_fraction=1.0`、`contact_slop_m=0.002` 为 20 Hz 重力步进下
  避免穿透累计的选择（0.8/0.005 会稳态残留约 8 mm）；稳态实测 -0.002 m。`ground_clearance_m` 是采样点
  真实最小间隙，旧 `clearance_m` 保留兼容公式在倾斜/残骸会显著为负，不用于接触判定。
- **稳定支撑判定**：要求 ≥3 个同时接触采样点（`stable_min_contacts=3`）+ 线/角速度阈值持续 20 tick；
  物理上两点支撑的细杆/双着陆腿可能无法报 `Landed`，后续可按支撑多边形/接触法向锥改进。
- **结构载荷平滑窗口**：`structural_load_duration_s=0.03` 将接触 Δv 折算为载荷加速度
  `Δv/max(dt,0.03)`；是数值冲量到关节载荷的显式工程假设（dt=0.05 有效 0.05 s），未改任何物理常数/
  关节强度；更高时间分辨率或真实接触柔度模型留待后续。断裂阈值仍为 v2 关节 `break_force`。
- **发射台压紧**：初始 tick 仅按 clearance≤0.01 m（≥-0.1 m）低速捕捉；偏置/倾斜超过阈值的场景走自由
  接触。压紧释放按 `thrust_n > weight*1.02`，无推力上升斜率/夹具弹性。
- **摆管几何**：`gimbal_pivot_local_m` 使用当前装配 COM 相对位置（燃料消耗会微移，实测1 tick 5.9e-5 m），
  `Derived` 在零推力时返回静态几何（保留指令角字段但不体现偏转）；摆角限幅/速率仍由飞控实现。
- **craft-serve**：`move_part` 子树位置按 identity 子旋转平移（非单位 rot 尚未支持）；`save` 在 Windows
  为 `.tmp+remove_file+rename` 非严格原子替换；undo 深度 100；`open` 不保留未保存原文件的备份；
  多根离散包新增 root 需显式 `replace_root:true`；`validation.errors` 目前始终空数组（错误通过 `ok:false`
  与 error.code 返回）。
- **JNO 桥接**：外部 JNO 层级常有非原生节点配对（如 truss 父件挂 crew）；`infer_connection_nodes` 精确
  匹配失败后回退最佳可用节点，仅保证桥接可编译/可运行，不代表原生节点语义；长期仍以 `pcw.craft/1`
  原生编辑器与目录节点为准。
- **旧场景**：默认 legacy 地面/旧飞控语义保持不变；rigid 基准 30 s 高度 1835.42 m（v2 1833.30 m），
  差异来自压紧释放 1 tick 离散延迟，未调物理常数。

### 下一轮路线
- 解析凸体/GJK 或连续碰撞检测；支撑多边形静稳定判定；接触柔度/真实结构载荷时长；
  多天体/地形高度场与非球形天体；飞控 RCS 推进剂消耗与反作用轮独立建模；
  `craft-serve` 非单位旋转移动、对称镜像/批量编辑、文件级原子保存与并发会话；
  UI 端对接仅通过 `Derived`/`CraftAnalysis`/craft-serve JSON 契约验证。

---

## v4 遗留事项与已知限制
- **默认满载 TWR<1**：默认三件套 fill=1 海平面推力 91.28 kN / 湿重 124.98 kN → TWR 0.7305；物理原因是真空优化喷管（r_exit 0.55 m、面积比 21.01）在海平面出口过膨胀压力损失约 96.3 kN。当前不修改推力/喷管常数，不要求默认载具入轨；飞控/Stage0/轨迹验证使用 fill=0.55（TWR 1.2006）或 fill=0.5 亚轨道上抛；UI 默认新建试飞可降低加注量或等待后续地面型号发动机。
- **爆炸/损伤模型**：`damage_energy_per_hp_j=180`、`damage_min_impact_speed_m_s=1.0`、`explosion_energy_per_kg_j=2.0e7 J/kg`、`radius=clamp(2*(E/1e6)^(1/3),0.5,500) m`、`blast_impulse=6e-5*sqrt(2mE) N·s`、近场 dv 上限 30 m/s、链式上限 4/间隔 2 tick、二次伤害 0.35·max_hp·falloff 均为工程/玩法级简化参数，非 CFD/爆炸冲击波求解；后续可做可配置/压力容器真实破裂模型。
- **全毁残骸**：不再作为零质量刚体求解；当前策略是标记 `inert_debris=true` 并冻结位置（不参与 orbit/ground），存活连通残骸继续刚体物理并落稳；未实现残骸碎片小刚体/长期烧蚀。静止接触伤害阈值 1.0 m/s 为离线标定近似，避免重力步进累计损伤。
- **轨迹/地球物理**：`trajectory` 为两体 Kepler 要素 + RK4 外推，不含 J2/自转/大气阻力/太阳/月球/多体（scenario orbit 域仍可独立开启扰动）；预测撞地截断，行星视图只读；历史 cap 24000 点/实体、预测抽稀 ≤241 点；未做月/火星等其他天体轨迹根数接口（字段以 Earth 常量为准，后续多天体需扩展 body/radius/mu 动态来源）。
- **碰撞几何**：继续沿用 v3 采样接触点/凸体近似，无连续碰撞检测/解析凸包 GJK；结构载荷用 0.03 s 平滑；储罐/控制舱半径不匹配允许但无应力集中/局部屈曲模型；全毁实体当前不删除而保留 inert 标记供事件/查询追踪。
- **飞控假设**：RCS/陀螺力矩上限 (600,600,300) N·m 且不耗推进剂，TVC 响应/限幅/饱和为工程近似；`cabin` 等 legacy 代码与伞/五件套保留但不暴露 MVP 目录；JNO XML 兼容仅导入桥接，若未来需要更多 JNO 节点回退或旧夹具回归需在 tools 层继续维护。
- **验证与 UI 对接**：真实全量结果以 `reports/core/mvp_v4.json/md`、`benchmark.json/md`、`engine_nozzle.md`、`verify_core_engine/verification_report.*` 为准；本轮未做 git commit/push；UI 如遇到接口字段或默认 TWR/加注提示需按冻结契约联调，不在核心层擅改 UI 文件。
