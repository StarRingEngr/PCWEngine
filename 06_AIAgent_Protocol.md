# 06 AI 操控协议与权限

## CIL 定义
- 按 Command Interface Layer 处理，不嵌入 .NET CLR。
- 需要 CLR 时走协议层绑定，不进核心。

## 协议能力
- 命令：步进、暂停、恢复、配置、加载场景、发输入。
- 查询：状态、派生量、事件、快照、遥测。
- 批量：批量步进、批量查询、录制/回放。
- 自主测试：断言接口、基准运行、报告产出。

## 权限分级
- 只读：查询。
- 控制：命令、步进、暂停。
- 状态修改：改物理状态（需显式授权，审计记录）。
- 配置：改步长/模型/协议（需显式授权）。

## 审计
- 所有命令带来源标识，记录审计日志。
- 回放可重现命令序列。

## 无头优先
- CI/自主测试默认无头形态。
- 协议版本化，向后兼容策略在此文档维护。

---

## 实现附录（pcw-protocol，2026-12-28）

### 传输与报文
- 本地 IPC：JSON Lines（每行一个 JSON 对象），默认 stdio（`pcw-headless serve [--scenario <file>]`）；可选 TCP（`--tcp 127.0.0.1:<port>`，每个连接独立会话，顺序服务）。
- 请求：`{"protocol":"pcw/1","id":<u64>,"source":"<来源标识>","payload":{"op":"hello|command|query|batch", ...}}`。
  - `command` 载荷直接是 `pcw-core` 的 `Command`（serde 标签字段 `command`）；`query` 载荷直接是 `Query`（标签字段 `query`）。
  - `batch`：`{"op":"batch","ops":[<payload>, ...]}`，逐项独立返回 `{"ok":true,"result":...}` 或 `{"ok":false,"error":{...}}`；嵌套深度上限 4，超限返回 `invalid_argument`。
- 响应：`{"protocol":"pcw/1","id":<u64>,"ok":true,"result":<值>}` 或 `{"protocol":"pcw/1","id":<u64>,"ok":false,"error":{"code":"...","message":"...","hint":"(可选)"}}`。
- 事件通知：命令产生的新核心事件在响应行之后逐行发送：`{"notification":"event","protocol":"pcw/1","event":<SimEvent>}`。按事件 id 游标只发送新事件；查询不产生通知；也可用 `query: events` 权威拉取。

### 实现的操作集
- `hello`：握手。请求可带 `protocol_version`、`client`；成功返回 `protocol`、`protocol_version`、`min_supported_version`、`supported_versions`、`capabilities`、`permissions`、`scenario_loaded`、`scenario`、`compatibility_policy`。`protocol_version` 不匹配返回 `incompatible_protocol_version`。
- 命令 `Command`：`Step {ticks}`、`Pause`、`Resume`、`SetTimeScale {scale}`、`LoadScenario {scenario}`、`SendInput {entity, throttle?, pitch?, yaw?, roll?}`、`SetState {entity, pos?, vel?, mass?, attitude?, ang_vel?}`、`Configure {dt_core?, domains?, history?}`、`RecordStart {label?, checkpoint_interval?}`、`RecordStop`、`Replay {recording}`、`GrantPermission {permission, grant, reason}`、`ScheduleEvent {tick, kind, message?, data?}`。
- 查询 `Query`：`State`、`Derived`、`Events`、`CausalChain`、`Snapshot {kind:"full"|"delta"}`、`History`、`Telemetry`、`Audit {limit}`、`Permissions`、`Capabilities`、`Recording`、`Models`、`PartCatalog`（只读扩展，见下）。
- 错误码：`bad_request`（JSON/载荷无法解析）、`unsupported_operation`（未知 op 或未知 command/query 变体，不改变引擎状态且 id 保留）、`incompatible_protocol_version`、`no_scenario_loaded`（空会话执行数据操作）、`permission_denied`、`invalid_argument`（参数/状态约束不满足）、`execution_failed`（其他引擎错误）。

### 只读扩展：零件目录与推进遥测（第一次飞行 3D UI，2026-12-28）
本次只做**只读、增量、向后兼容**的协议/核心扩展，不改变既有命令/查询语义、物理模型、零件参数、10_Verification 阈值与确定性：

- `hello.capabilities` 新增 `query:part_catalog`。
- 新增查询 `{"query":"part_catalog"}`（`Query::PartCatalog`，`name()=="part_catalog"`，只读，不改变状态、不产生事件/审计副作用）：返回
  `{"catalog":"builtin","count":13,"parts":[PartDef...]}`。`PartDef` 字段沿用核心内置目录：`id/name/category/dry_mass/size{xyz}/resources{...}/engine/break_force/stiffness/metadata`。UI（`pcw_ui`）以此作为零件事实唯一来源（视觉形状映射独立于核心目录；未知 def 使用通用兜底几何）。
- `Derived` 响应新增只读字段（旧客户端可忽略）：
  - `engine_active: bool`：最近一个 tick 推进域是否实际产生推力（FFRE 占位恒为 false）；
  - `thrust_n: f64`：最近一个 tick 实际推力大小（N；节流为 0 或推进剂耗尽时为 0）；
  - `mass_flow_kg_s: f64`：最近一个 tick 实际推进剂质量流率（kg/s；关闭时为 0）；
  - `thrust_to_weight: f64`：`thrust_n / (mass_kg * g0)`，`g0 = 9.80665`（`STANDARD_GRAVITY`）；
  - `vertical_speed_m_s: f64|null`：速度在中心天体径向（发射点向上）的分量；
  - `horizontal_speed_m_s: f64|null`：速度切向于中心天体径向的分量大小。
- 实现位置：`pcw-core/src/command.rs`（`Query::PartCatalog`）、`simulation.rs`（每 tick 起始清空推进诊断并实现目录查询）、`world.rs`（`Diagnostics` 追加 `thrust_n/mass_flow_kg_s/engine_active`，均 `#[serde(default)]`，不参与 `state_hash`/快照）、`domain/propulsion.rs`（`STANDARD_GRAVITY`，每 tick 写入诊断；FFRE 明确写 0/false）、`derived.rs`（汇总为 Derived 字段）。
- 测试：`crates/pcw-protocol/tests/protocol.rs::part_catalog_and_propulsion_derived_readonly_fields`（直接加载 `scenarios/rocket_first_flight.json`，核对目录字段、湿重 3060 kg、推力 60000 N、质量流率≈17.7342 kg/s、TWR≈2.0、垂直速度=静止/上升总速度、节流归零后推力/流率/active 归零）；`cargo test --workspace` 共 41 项通过；`pcw-headless verify` 保持 8/8。

### 权限与审计（实现细节）
- 全新会话仅授予 `read_only` + `control`（AI 默认）；`state_modify`、`config` 必须由人类显式授权。
- `GrantPermission` 仅 `human*` / `scenario*` 来源可调用；该命令不受 `config` 前置权限限制（否则新会话无法完成首次授权），但 AI 来源调用会被拒绝并记审计。
- 所有命令（允许或拒绝）写入审计日志：`source`、`action`、`tick`、`permission`、`allowed`、`detail`；拒绝时错误消息以 `PermissionDenied:` 映射为 `permission_denied`。
- 状态约束：`Configure` 仅 tick 0 允许（否则 `invalid_argument`）；`RecordStart` 仅 tick 0 允许；`RecordStop` 需有活动录制；`Replay` 需 `state_modify`；`LoadScenario` 需 `config` 且录制中拒绝；`Step` 为显式 tick 预算，暂停状态下仍可执行（暂停只影响实时墙钟步进）。
- 首个场景由人类通过启动参数 `--scenario` 提供；AI 未获 `config` 时不能 `LoadScenario`。

### 兼容策略（本文件维护）
- 主版本由协议名 `pcw/1` 固定，`protocol_version = 1`；协议名缺失/不匹配或 `hello.protocol_version` 不匹配 → `incompatible_protocol_version`，服务保持运行不崩溃。
- 次版本向后兼容：请求新增字段一律可选（serde default）；响应可新增字段；可新增错误码与通知类型；客户端应忽略未知字段与未知通知类型。
- 未知操作/命令/查询变体：结构化 `unsupported_operation` 错误（提示支持的变体），不改变引擎状态。
- 破坏性变更（移除/改变既有字段语义）必须提升主版本为 `pcw/2`；草案建议新旧主版本至少并存一个发布周期（待人工确认）。
- 兼容性测试：`crates/pcw-protocol/tests/protocol.rs` 中 `hello_and_version_negotiation`、`batch_unknown_ops_and_malformed_input` 覆盖握手/不兼容版本/未知操作/id 保留。

### C ABI 与绑定
- 头文件：`crates/pcw-protocol/include/pcw_protocol.h`；crate 产出 `rlib`、`cdylib`、`staticlib`。
- 导出：`pcw_protocol_version`、`pcw_protocol_name`、`pcw_create(scenario_json)`、`pcw_destroy`、`pcw_request`、`pcw_drain_events`（返回 JSON 数组字符串）、`pcw_last_error`、`pcw_string_free`。
- 空会话（`pcw_create(NULL)`）仅支持 `hello`，数据操作返回 `no_scenario_loaded`；无效场景 JSON 仍返回句柄，`pcw_last_error` 给出原因，`pcw_request` 返回 `no_scenario_loaded`；空句柄调用返回 `invalid_handle`。
- 不嵌入 CLR；外层（含 Python `tools/pcwtools` 辅助包）均通过协议/ABI 交互，核心仍为纯 Rust（仅 serde/serde_json）。

### 自主测试接口
- `pcw-verify`：`run_all()` 返回 `VerificationReport`，`write_report()` 写 Markdown/JSON；CLI：`pcw-headless verify [--out reports]`，退出码 0=全过、2=有未过项（AI 自测）。
- `tools/pcwtools`（可选，标准库 Python）：`verify` / `summary` / `export-scenarios` / `demo-client`。
- 第一次飞行 3D UI 的独立测试与冒烟：`py -m pytest pcw_ui/tests`（8 项，含无界面自动冒烟、实时时钟驱动暂停/倍率/重置、坐标/相机/拾取、QtQuick3D UI 冒烟）；`py -m pcw_ui.smoke --report reports\first_flight\auto_smoke.json`（无界面真实引擎 600 tick 验收）；`py -m pcw_ui --evidence-dir reports\first_flight`（脚本化截图/数据采集）。

### 部署与安全说明
- 请求中的 `source` 由调用方自报；本地单用户 IPC 进程内信任，若跨机/对外暴露需在其前增加认证层（不在本版本范围）。