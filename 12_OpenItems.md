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

> 仍未决的开放项见上方“待定义”列表；其中协议兼容策略细节、精度阈值数值已有实现草案，但签核与最终数值仍待人工确认。