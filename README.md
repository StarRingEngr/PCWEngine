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
crates/pcw-core/                核心库：时间/状态/参考系/积分器/建造/域模型/命令与查询/录制回放/多人同步
  src/{math,physics,event,frames,state,integrator,builder,scheduler,scenario,derived,world,command,recorder,sync,simulation}.rs
  src/domain/{mod,propulsion,orbit,atmosphere,ocean,ground,thermal,structure}.rs
crates/pcw-verify/              可执行验收基准 B1–B8（scenarios.rs / benches.rs / report.rs）
crates/pcw-protocol/            版本化协议 pcw/1：EngineSession、stdio/TCP JSON-lines、C ABI（include/pcw_protocol.h）
crates/pcw-headless/            无头 CLI：run / record / replay / serve / verify / export-scenarios / models / version
crates/pcw-render-host/         只读渲染宿主占位 crate（消费快照/事件、表现层插值；不含 GPU/窗口）
scenarios/*.json                10 个固化的可审阅场景（由 export-scenarios 生成）
reports/verification_report.md|json   AI 自测报告（阈值标注草案，待人工签核）
reports/human_check_report.md    最近一次人工预检结果（H01–H13）；human_signoff_template.md 为签核模板
scripts/human_check.py           人工介入一键预检脚本（cargo test / verify / CLI / 协议 / C ABI ctypes / REPL 冒烟）
HUMAN_TEST_GUIDE.md              人工测试介入指南（复跑、REPL 剧本、签核、故障排查）
examples/serve_demo.jsonl       协议演示请求脚本（serve --script）
examples/rocket_assembly_recording.json  录制/回放样例（PCWRecording/1，700 tick，含 2 条脚本输入）
tools/pcwtools/                 可选 Python 标准库辅助包（repl 交互控制台 / verify 汇总 / 场景导出 / 协议客户端）
```
各文档的实现附录：`06`（协议报文/权限/兼容策略/C ABI）、`08`（同步细节）、`10`（基准实现与实测结果）、`12`（全部决策记录与开放项状态）。

### 常用命令（Windows PowerShell，仓库根目录）
```powershell
cargo test --workspace                          # 单元 + 协议/渲染集成测试
cargo build --release -p pcw-headless
.\target\release\pcw-headless.exe verify --out reports   # 跑 B1–B8 并写报告；0=全过 2=有未过
.\target\release\pcw-headless.exe export-scenarios --out scenarios
.\target\release\pcw-headless.exe run --scenario scenarios\rocket_assembly_launch.json --ticks 600
.\target\release\pcw-headless.exe record --scenario scenarios\rocket_assembly_launch.json --ticks 600 --out examples\rocket_assembly_recording.json
.\target\release\pcw-headless.exe replay examples\rocket_assembly_recording.json
.\target\release\pcw-headless.exe serve --scenario scenarios\rocket_assembly_launch.json --script examples\serve_demo.jsonl
.\target\release\pcw-headless.exe models
# 可选：Python 辅助
$env:PYTHONPATH = "D:\PCWEngine\tools"; python -m pcwtools summary
$env:PYTHONPATH = "D:\PCWEngine\tools"; python -m pcwtools demo-client --scenario scenarios\rocket_assembly_launch.json
# 人工介入测试（推荐从一键预检开始；详见 HUMAN_TEST_GUIDE.md）
python scripts\human_check.py                   # 全量预检；--fast 跳过 cargo test
$env:PYTHONPATH = "D:\PCWEngine\tools"; python -m pcwtools repl --scenario scenarios\rocket_assembly_launch.json
```

### 自主验收结论（AI 自测，release/Windows x86_64）
- 测试：`pcw-core` 16 项单元测试、`pcw-protocol` 7 项集成测试、`pcw-render-host` 2 项测试全部通过。
- 基准：**B1–B8 全部 8/8 通过**（B1 7.45e-8；B2 2.27e-5；B3 1.11e-4；B4 0 m；B5 最大 v/c < 1 且 401 次钳制；B6 0 不一致；B7 0 不一致；B8 峰值 204.87 MiB）。详见 `reports/verification_report.md`。
- **所有阈值仍为 10_Verification 草案数值，标注 `draft — pending human sign-off`；最终通过标准待人工签核。**
- 人工介入就绪：`python scripts\human_check.py`（H01–H13 一键预检，含真实加载 `pcw_protocol.dll` 验证 C ABI 与 REPL 冒烟）全部 PASS；`python -m pcwtools repl` 提供交互式人工控制台；`scenario.commands` 脚本输入在 `run`/`record` 中按 tick 应用并进入录制/回放。

### 边界与待办（人工）
- 渲染/表现层（07）：`pcw-render-host` 仅为只读数据流占位，不含真实渲染后端；归人工主攻。
- 阈值签核与是否收紧（10）、12 中其余待定义项（FFRE、人数上限、网络环境等）。
- 多人同步（08）目前为库级权威状态机 + 单元测试，未接入独立网络传输层。
- 协议 `source` 字段为自报，本地 IPC 信任；对外暴露前需加认证层。