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

> 人工测试/签核请直接看：**`HUMAN_TEST_GUIDE.md`**（一键预检、REPL 剧本、签核流程）。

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
```
各文档的实现附录：`06`（协议报文/权限/兼容策略/C ABI）、`08`（同步细节）、`10`（基准实现与实测结果）、`12`（全部决策记录与开放项状态）。

### 常用命令（Windows PowerShell，仓库根目录）
```powershell
cargo test --workspace                          # 40 项：核心单测 + 协议/渲染/场景集成测试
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
- 覆盖：40 项 `cargo test`（`pcw-core` 16、`pcw-protocol` 7、`pcw-render-host` 2、`pcw-verify/tests/scenarios.rs` 15）+ B1–B8 基准 + 场景导出 + run/record/replay + stdio `serve --script` + `EngineClient` 权限/审计 + `ctypes` 实际加载 C ABI + REPL 管道冒烟 + 真实 TCP `serve --tcp` 往返。
- 本地复现 CI：`cargo build --release --workspace --locked; python scripts\human_check.py`（退出码 0 即绿）。
- 规则：在上述门禁绿灯前不进入 M5 渲染/可视化与人工交互验收；推送/PR 时由 GitHub 托管运行（本仓库若未配置 remote，则以本地等价脚本为准）。

### 自主验收结论（AI 自测，release/Windows x86_64）
- 测试：`pcw-core` 16 项单元测试、`pcw-protocol` 7 项集成测试、`pcw-render-host` 2 项测试、`pcw-verify` 场景/域/交互/同步集成测试 15 项，共 **40 项全部通过**。
- 集成测试覆盖：10 个样例场景的确定性与 JSON 往返、非法配置快速失败、脚本命令经命令总线起飞/关机/滑行（重复运行哈希一致；Windows 实测 `state_hash=30b9138d85feb920`）、交互油门起飞与 Liftoff/Cutoff 事件、海洋浮力平衡、地面漫游切向牵引（修复每 tick 重力法向冲量摩擦抵消牵引的缺陷）、再入热节点升温与一次性过热、三种轨道积分器能量守恒与一致性、齐奥尔科夫斯基火箭方程、结构超载解体与因果链、FFRE 占位告警、快照恢复/增量快照/稀疏历史窗口、定时事件与查询、多人同步权威状态机与重连。
- 基准：**B1–B8 全部 8/8 通过**（B1 7.45e-8；B2 2.27e-5；B3 1.11e-4；B4 0 m；B5 最大 v/c < 1 且 401 次钳制；B6 0 不一致；B7 0 不一致；B8 峰值 204.87 MiB）。详见 `reports/verification_report.md`。
- **所有阈值仍为 10_Verification 草案数值，标注 `draft — pending human sign-off`；最终通过标准待人工签核。**
- 人工介入就绪：`python scripts\human_check.py`（H01–H14 一键门禁/预检，含真实加载 `pcw_protocol.dll` 验证 C ABI、`serve --tcp` 真实套接字与 REPL 冒烟）全部 PASS；`python -m pcwtools repl` 提供交互式人工控制台；`scenario.commands` 脚本输入在 `run`/`record` 中按 tick 应用并进入录制/回放。

### 边界与待办（人工）
- 渲染/表现层（07）：`pcw-render-host` 仅为只读数据流占位，不含真实渲染后端；须在 CI 门禁绿灯后由人工主攻。
- 阈值签核与是否收紧（10）、12 中其余待定义项（FFRE、人数上限、网络环境等）。
- 多人同步（08）目前为库级权威状态机 + 单元测试，未接入独立网络传输层。
- 协议 `source` 字段为自报，本地 IPC 信任；对外暴露前需加认证层。