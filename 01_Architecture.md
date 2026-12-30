# 01 系统架构

## 分层
1. PCWCore（Rust）：状态、物理、调度、事件、快照、录制。无渲染、无 UI。
2. PCWProtocol：版本化命令/查询/事件协议，本地 IPC + C ABI 绑定。
3. PCWRenderHost：独立进程，消费快照/事件；实时模式 + 离线电影模式。
4. PCWTools：Python 工具层，配置、分析、编排、数据转换、AI 胶水。

## 边界规则
- 核心不依赖渲染、不依赖 Python、不嵌入 CLR。
- 渲染层只读核心输出，不反向改物理状态。
- AI 通过协议操控核心，权限分级（见 06）。
- 玩法层作为 RenderHost/Tools 之上的独立模块，不进核心。

## 进程形态
- 库形态：供测试、离线批处理、嵌入。
- 进程形态：核心作为权威服务器或单机本地服务。
- 无头形态：CI/自主测试默认形态。

## 通信
- 控制面：命令、查询、配置（低频）。
- 数据面：状态快照、事件流、遥测（高频，可共享内存/批量）。
- 协议版本化，向后兼容策略写入协议文档。

## 模块划分（核心内）
- Scheduler：tick、子步、事件队列。
- StateStore：实体状态、稀疏历史、快照。
- FrameGraph：参考系树与转换。
- DomainPlugins：轨道/大气/海洋/地面/推进/热/结构。
- Builder：零件图与质量属性聚合。
- Recorder：录制、回放、确定性校验。
- CommandBus：命令、权限、审计。

## 原生载具格式与外部桥接（2026-12-28）
- 自研原生载具文档格式 `pcw.craft/1`（`.pcwcraft.json`：`craft` 清单 + 内嵌可运行 `scenario`）与 `tools/pcwformats/` 原生包工具链；面向未来 VAB/载具库/运行时，是核心、数据模型与 UI 的共同事实来源。
- 外部 SimpleRockets 2 / Juno XML 仅通过 `tools/pcwformats/jno/` 临时导入适配器转为原生包；核心 `pcw-core` 不出现任何外部类型名或专用字段，`source_ref`/`source_meta` 只作可选诊断/透传。未来自研编辑器成熟后可整体移除该适配器而不影响核心与原生格式（详见 `docs/JNO_BRIDGE.md`）。
- 核心只读增量扩展：5 个原生 `PartDef`、`PartPlacement.overrides`（通用实例级参数覆盖）、`Query::CraftAnalysis`（`craft_analysis`）与 `Derived.clearance_m`。

## 核心引擎 v2 架构补充（2026-12-28）

- **固定域顺序**：`flight_control → propulsion → orbit → atmosphere → ocean → ground → thermal → structure`
  （`crates/pcw-core/src/domain/mod.rs::DOMAIN_ORDER`）。`flight_control` 先做目标管理/姿态误差/TVC+RCS 分配并写命令化摆角，
  `propulsion` 再按当前 active/throttle/摆角计算多发动机推力与质量流率；Stage 动作在 tick 起始/命令执行时先于推进与飞控生效，
  同 tick 内完成“Stage 激活→推力/摆角→姿态响应”，保证确定性与录制/回放一致。
- **推进子系统**（`domain/propulsion.rs`）：引擎规格新增喷嘴/摆管参数（全部 `serde(default)`，旧规格无喷嘴走兼容模型）；
  等熵喷嘴求解（面积-马赫关系→`p_e`/`T_e`/`v_e`）、节流腔压缩放、出口/环境压力推力、最小节流与一/二阶响应、多发动机
  逐台运行状态 `EngineRuntimeState`（按 uid 独立，共享装配资源按各台 mdot 分摊）、TVC 实际摆角限速/作动器滞后。
  `CraftAnalysis`、实时 `Derived`、`EngineIgnition` 事件共用同一套 `operating_point`/喷口函数，单点事实来源。
- **飞控与气动**（`domain/flight_control.rs`、`domain/atmosphere.rs`）：`FlightControlConfig` 配置 PD+I/TVC/RCS/地面锁定；
  `FlightControlRuntimeState` 存目标、积分误差、摆角、饱和标志；刚体欧拉方程 `Iω̇+ω×(Iω)=τ` 与四元数运动学；
  `aero_model="full"` 时逐件外形计算 CP/法向力/阻力并在 CP 施加力矩 + 动压阻尼；降落伞阻力作用于质心。
  旧场景未启用该域保持原一体化姿态/旧气动路径。
- **Stage 状态机**（`stage.rs`）：`StagePlan`（`Vec<StageDef>`）驱动 `ignite_engines/shutdown_engines/deploy_parachute`；
  `jettison` 显式降级 `StageActionSkipped`；完成/幂等状态存于 `Entity.stage_runtime` 并派生到 `Derived`/`Query::StagePlan`。
  无 plan 的旧场景走 legacy 行为。
- **Builder/数据模型**（`builder.rs`）：`PartDef.property_schema` 提供只读属性描述（key/label/group/unit/kind/value/editable/options）；
  `PartPlacement` 展开为 `AssemblyPart`（原生 dry_mass/size/resources/engine/parachute，`fill` 控制可消耗推进剂初始量）；
  质量/COM/惯量按逐件安装位置与当前资源分布计算并随燃料消耗更新；`contact_radius` 用于发射台接触与离地判定。
- **协议/共享契约**（`pcw-protocol` + `simulation.rs`）：`hello.capabilities` 与 `Query::Capabilities.features/domain_order` 暴露 v2 能力；
  新命令 `activate_next_stage`/`set_attitude_target`，新查询 `stage_plan`，`CraftAnalysis`/`PartCatalog.property_schema`/`Derived`
  新字段全部纳入 `pcw/1` 向后兼容增量与录制/回放哈希；旧客户端可忽略未知字段/事件。
- **格式工具层**（`tools/pcwformats/`）：v2 编译仅从 JNO XML 取拓扑/位置/视觉盒/fill/activationStage，物理参数全部用原生
  `PartDef` 标称值，不生成 per-instance overrides；自动生成 `stage_plan`；`benchmark.py` 提供 `pcw.benchmark/2` 与喷口表；
  `schema.py` 校验 stage_plan/原生参数/无 overrides/warnings；报告在 `reports/core/`。
---

## 核心引擎 v3 架构补充（2026-12-29）

- **新增核心模块 `pcw_core::craft_edit`**：无 UI 依赖的 `CraftEditor` 状态机，负责分发包打开/归一化、
  目录节点推断与连接生成、编辑操作校验、100 步 undo/redo、质量/COM/接触半径重算、把 craft 同步回
  embedded scenario 后调用真实核心求解生成 `CraftAnalysis` 与 validation、完整包保存。每次成功变更
  revision+1；失败不改变状态/栈。
- **进程入口 `pcw-headless craft-serve`**：仅依赖 `pcw-core`，JSON-Lines stdin/stdout（stdout 纯协议行，
  日志走 stderr），支持 `--craft` 预打开与 `--script` 脚本；与运行时 `serve` 并行存在、互不改变。
  承载编辑服务的长期边界在核心层（可被未来 GUI/CLI/自动化复用），UI 只作为 JSON 客户端。
- **数据流**：`JNO XML`（临时桥）→ `tools/pcwformats`（schema 校验/connections/UID 稳定）
  → `pcw.craft/1` package（craft + embedded scenario）→ `Simulation` / `CraftEditor` / `serve`；
  原生格式与 `PartCatalog` 是唯一真源，外部 XML 字段不得反向主导领域模型。
- **地面域双模型共存**：`GroundConfig.collision_model` 在域内分派 legacy/rigid_body，legacy 代码路径保持
  逐行旧行为；rigid 求解器使用真实装配惯量、采样接触点与共享 `gimbal_dir`（飞控/Derived 共用）避免
  第二套几何实现。
- **验证/报告流水线**：`v2_probe`/`v3_ground_probe`/`v3_gimbal_probe` 为只读实测例程；report JSON/MD
  在 `reports/core/`，测试 `v2_engine.rs`（11）、`v3_engine.rs`（12）、`pcw-protocol` 与
  `tools/pcwformats/tests`（35）作为门禁；不引入新外部依赖（requirements.txt 不变）。
- **兼容边界**：v3 新字段全部 serde default/可选，协议仍 `pcw/1`；旧场景与旧包可继续打开/运行，
  新 `serve` 能力字符串为增量发现项。UI 相关文件与文档不在核心层修改范围。

---

## v4 架构补充（MVP 原生数据链路与新增模块）
- 新增 `crates/pcw-core/src/v4.rs`：唯一 v4 坐标转换（legacy `pcw_body_z_down` ↔ craft-local +X右/+Y上/+Z后）、四元数/惯量变换、圆台体积/斜高、控制舱/储罐/喷管质量-容量-发散效率公式、地球常数与 `EngineGeometryInfo`；`builder/derived/simulation/craft_edit/ground/flight_control/propulsion` 全部复用该模块，禁止各域自行交换坐标或重复几何公式。
- 默认新建设计链路：`craft-serve catalog` → `new {"controller":"ctrl_uncrewed"}` → `add_part`/`set_geometry`/`set_property`（参数化圆台/喷管）→ `save_as` 产出 `pcw.craft/1` package（已是自带 scenario/单级 stage_plan 的自包含载具）→ `pcw-headless` 运行/验证；`fixtures/crafts/mvp_v4.pcwcraft.json` 由真实 craft-serve 生成，旧 `fixtures/crafts/new.pcwcraft.json` 继续回归。外部 JNO XML 仍仅导入桥接，不主导目录/几何/协议。
- 运行/质检链路：`Builder resolve_v4_part` 在目录/分析/运行共享几何与质量真源；每步刷新质量/COM/惯量；`ground` 产生 HP/损伤/爆炸/残骸并写事件；`structure` 处理断关节与惰性全毁残骸；`orbit`/`ground` 跳过 inert/零质量实体；`Derived` 统一输出 craft-local 与 legacy 别名，`CraftAnalysis` 统一输出目录/MVP/告警/质量预算。
- 轨迹查询由 `Simulation::trajectory_query`（两体轨道要素 + RK4 预测 + `world.record_trajectory_sample` 0.25 s 历史）实现，`Query::Trajectory` JSON 名 `trajectory`，协议仍 `pcw/1` 且为增量 capability。
- 测试/报告：Rust `crates/pcw-core/tests/v4_engine.rs`（7 项覆盖公式/目录/craft-serve/COM+摆管/喷管/碰撞爆炸残骸/无自动干预/轨迹）、`v3_engine.rs`（12）、`v2_engine.rs`（11）、core 单元（18）、`pcw-protocol`（12）、`pcw-verify`（15）、`pcw-render-host`（2），Python `pytest`（36）；`tools/pcwformats/{schema.py,benchmark.py,mvp_v4_report.py}` 与 `fixtures/crafts/mvp_v4.pcwcraft.json`；所有实测报告在 `reports/core/`（`mvp_v4.{md,json}`、`benchmark.*`、`engine_nozzle.md`、`flight_control.md`、`ground_collision.md`、`craft_edit_service.md`、`verify_core_engine/`）。
- 约束边界：核心只修改 `crates/**`、`tools/pcwformats/**`、`fixtures/**`、`scenarios/**`、根 `docs/*.md`（非 agent_docs）与 `reports/core/**`；不触碰 `pcw_ui/**`、`agent_docs/**`、`reports/ui_redesign/**`、`docs/UI_DESIGN.md`、原 JNO XML、`requirements.txt/README/HUMAN_TEST_GUIDE/根 reports/verification_report.*`。
