# PCWEngine 人工测试介入指南（HUMAN_TEST_GUIDE）

> 目的：AI 已完成 00–12 文档约定的核心库、无头进程、协议层、自主验收基准与报告（提交 `98b31a1` 起）。
> 本指南让**人工在 10–30 分钟内完成介入测试与验收签核**：一键预检 → 阅读报告 → REPL 亲手操作 → 填写签核。
>
> 当前状态：AI 自测 **B1–B8 8/8 通过**，全部自动化门禁 **H01–H14 14/14 PASS**（40 项 `cargo test`），但所有阈值均为草案（`draft — pending human sign-off`），**最终通过标准由你签核**。
> 渲染/可视化/人工交互之前的所有自动化测试由 CI 执行（`.github/workflows/ci.yml`，Windows + Linux 矩阵，调用同一 `scripts/human_check.py`）；人工在 CI 绿灯后介入。

---

## 0. 环境与前置条件

- 系统：Windows 10/11 x64（本机已验证；Linux/macOS 的 Rust/Python 部分同样可用）。
- 工具：Rust 工具链（`cargo` / `rustc`，已安装）；Python 3.9+（本机 3.13，仅用于预检脚本和交互式 REPL，**引擎核心为纯 Rust，不依赖 Python**）。
- 工作目录：`D:\PCWEngine`（git 仓库，当前分支 `main`）。

---

## 1. 一键预检（推荐第一步）

```powershell
cd D:\PCWEngine
python scripts\human_check.py
```

- 预计 1–3 分钟（含 `cargo test` 与 release 构建检查；已构建时很快）。
- 脚本会自动完成并逐项打印 `[PASS]/[FAIL]/[SKIP]`：
  - **H01–H03**：Python/平台、git 状态、release 产物（缺失时自动 `cargo build --release --workspace`）。
  - **H04**：`cargo test --workspace`（预期 40 项测试全部通过：pcw-core 16 + pcw-protocol 7 + pcw-render-host 2 + pcw-verify 场景集成 15）。
  - **H05–H06**：运行 `pcw-headless verify` 刷新 `reports/verification_report.{md,json}`；核对 8/8 通过、每项阈值均标注草案/待人工签核。
  - **H07–H09**：导出 10 个 `scenarios/*.json`；`run` 700 tick（含 `scenario.commands` 脚本输入）；`record`→`replay` 逐检查点哈希一致。
  - **H10**：`serve --script examples/serve_demo.jsonl` 核对 13 个协议响应（默认拒绝、未知操作、协议不兼容、事件通知）。
  - **H11**：通过 `pcwtools.EngineClient` 走真实协议：默认拒绝 → AI 自授权被拒 → `human:*` 授权 → 改状态成功 → 审计记录齐全。
  - **H12**：用 Python `ctypes` **实际加载 `target\release\pcw_protocol.dll`** 调用全部 C ABI 函数（`pcw_protocol_version/name/create/request/drain_events/last_error/string_free/destroy`），验证错误处理与空句柄防护。
  - **H13**：管道冒烟 `python -m pcwtools repl`（hello / throttle / step / derived / 默认拒绝 / grant / set_state / audit / quit）。
  - **H14**：启动 `pcw-headless serve --tcp 127.0.0.1:<临时端口>`，通过真实 TCP 套接字完成 hello → send_input → step → derived 往返并核对事件通知。
- 产物：
  - `reports/human_check_report.md` — 预检清单 + 基准指标快照；
  - `reports/human_signoff_template.md` — 签核单模板（**复制**为 `reports/human_signoff.md` 后填写）。
- 仅想快速看二进制与脚本（跳过 cargo test）：`python scripts\human_check.py --fast`。
- 退出码：`0` = 全部 PASS（READY，可人工介入）；`1` = 有 FAIL，按输出排错。
- CI 复跑：推送/PR 由 `.github/workflows/ci.yml` 在 Windows + Linux 上执行同一脚本（`cargo build --release --workspace --locked` + `python scripts/human_check.py`）；本地想模拟 CI 也直接运行上面两条命令。

**本次交付时的实际预检结果**见 `reports/human_check_report.md`（AI 已执行：全部检查项 PASS）。

---

## 2. 先读报告：`reports/verification_report.md`

报告每项包含：指标、实测值、单位、判定条件（草案阈值）、阈值状态、耗时、`details` JSON（可手算复核）。人工重点核对：

| 项 | 实测（release/Win x64） | 草案阈值 | 人工核对要点 |
|----|--------------------------|----------|--------------|
| B1 24h 轨道传播 | 位置误差 0.505 m / 轨道半径 6771 km = **7.45e-8** | < 0.01 | 阈值很宽松；是否收紧到 km 级或更严？参考解为解析开普勒。 |
| B2 再入落点偏差 | 47 m / 2069.5 km = **2.27e-5**（核心 494.96 s，参考 494.79 s） | < 0.05 | 是否保持 5%？参考解复用核心 DOPRI5（rtol 1e-11），建议用独立工具（如 scipy）复核一次。 |
| B3 能量/质量守恒 | 最大相对误差 **1.11e-4**（Δv 1.11e-4；质量 3.1e-14；能量 2.4e-10） | < 1e-3 | 同时校验椭圆轨道机械能、20 s 燃烧耗推进剂、Δv vs 齐奥尔科夫斯基。 |
| B4 参考系切换 | 连续性误差 **0 m / 0 m/s**（Earth→Moon，tick 19） | ≤1e-5 m、≤1e-9 m/s（AI 暂定） | 阈值数值与“平移惯性系”假设是否认可（见 12 决策记录）。 |
| B5 v < c | 最大 v/c = **0.999999999999**，SpeedClamped 事件 401 次 | < 1 且钳制事件 ≥ 2 | `details` 中查看钳制前后速度。 |
| B6 固定步长 | 不一致计数 **0**（2000 tick，step_digest 与 state_hash 全一致；B 被预算强制降速 2000 次） | == 0 | 确认“加速只降倍率、不丢步”。 |
| B7 回放确定性 | 不一致计数 **0**（5001 检查点 × 2 次回放，4 条命令） | == 0 | 确认检查点间隔为 1 tick。 |
| B8 内存预算 | 进程峰值工作集 **204.87 MiB**（1000 实体 × 3 零件，1000 tick，history 24 帧） | ≤ 4096 MiB | 度量对象是**整个验证进程**（Windows `GetProcessMemoryInfo.PeakWorkingSetSize`）；是否接受该口径。 |

> 报告中每项 `threshold_status` 与顶层 `draft_thresholds: true` 明确表示：**AI 通过了自测，但不代表阈值已获批准。**

---

## 3. 手动逐项复跑（可选，每条都可独立执行）

```powershell
cd D:\PCWEngine
cargo test --workspace                                     # 预期 25 项测试通过
cargo build --release --workspace                          # 生成 headless.exe、pcw_protocol.dll/.lib 等
.\target\release\pcw-headless.exe verify --out reports     # 8/8 PASS，退出码 0；NOTE 提示阈值草案
.\target\release\pcw-headless.exe export-scenarios --out scenarios
.\target\release\pcw-headless.exe run --scenario scenarios\rocket_assembly_launch.json --ticks 700
.\target\release\pcw-headless.exe models
```

说明：`run` / `record` 会按 tick 应用场景里的 `commands` 脚本（例如 `rocket_assembly_launch` 在 tick 0 满推力、tick 600 关机）。`serve` / REPL 不会自动执行场景脚本，由人（或 AI）通过协议输入控制——这正是人工测试要体验的路径。

---

## 4. 交互式人工测试：REPL（推荐 10 分钟）

REPL 是 `pcw-headless serve` 的交互客户端，所有操作都走与 AI 相同的 `pcw/1` 协议，可用 `audit` 看到每一步审计。

```powershell
cd D:\PCWEngine
$env:PYTHONPATH = "D:\PCWEngine\tools"
python -m pcwtools repl --scenario scenarios\rocket_assembly_launch.json
```

进入后出现 `pcw>` 提示符；输入 `help` 可看全部命令。建议按下面两条剧本体验：

### 剧本 A：权限默认拒绝 → 人工授权 → 审计（约 3 分钟）

```
hello                    # 握手：protocol=pcw/1 v1，permissions=['read_only','control']
status                   # tick=0, 实体 1，事件 0
throttle 1 1.0           # 控制权限即可：节流阀 100%
step 100                 # 推进 100 tick (5.0 s)，显示事件通知（EngineIgnition）
derived 1                # 高度 > 0（约 126 m 量级）、landed=false、质量已下降（约 3001 kg）
events 5                 # 最近事件列表
set_state 1 mass=800     # 预期：[协议错误] permission_denied（AI 默认无 state_modify）
audit 5                  # 应看到上面 set_state 被拒绝且 allowed=False
grant state_modify       # 以 human:repl 身份授权（返回 granted 含 state_modify）
set_state 1 mass=800     # 现在成功：实体 1 当前质量 800.0 kg
audit 10                 # 完整链条：human 授权 allowed=True、AI 改状态 allowed=True
quit
```

### 剧本 B：录制 → 回放一致性（新开一个 REPL；录制必须从 tick 0 开始）

```
record start 10 demo     # 开始录制，每 10 tick 一个检查点
throttle 1 1.0
step 200                 # 推进 10 s，期间产生事件与状态变化
record stop reports\my_recording.json   # 停止并保存 PCWRecording/1 文件到 reports\
grant state_modify       # replay 需要 state_modify（默认拒绝）
replay reports\my_recording.json        # 预期：ok=true, mismatches=[], commands_applied=1（throttle 输入被录制）
quit
```

其他值得试的命令：
- `configure dt_core=0.02`（在 tick 0 且先 `grant config` 后可用；推进后再试会被拒绝）；
- `snapshot delta`、`snapshot full`；
- `raw {"protocol":"pcw/1","id":99,"source":"ai:me","payload":{"op":"query","query":{"query":"permissions"}}}`；
- `scenarios`（列出 10 个可加载场景）、`models`、`capabilities`。

REPL 常见错误会打印 `[协议错误] code: message` 与中文提示；这是协议在按设计工作（默认拒绝、审计留痕），不是崩溃。

---

## 5. 协议层快速围观（不用进 REPL）

```powershell
.\target\release\pcw-headless.exe serve --scenario scenarios\rocket_assembly_launch.json --script examples\serve_demo.jsonl
```

13 条请求的响应逐行输出（10 条成功 + `permission_denied` + `unsupported_operation` + `incompatible_protocol_version`），并伴随 `notification:"event"` 行。协议与 C ABI 细节见 `06_AIAgent_Protocol.md` 实现附录；`include\pcw_protocol.h` 与 `target\release\pcw_protocol.dll` 可用于你自己的外部工具。

---

## 6. 人工签核流程

1. 复跑预检：`python scripts\human_check.py`（不要加 `--fast`），确认全部 PASS 且 `reports/human_check_report.md` 已更新。
2. 阅读 `reports/verification_report.md`，完成第 2 节表格的核对。
3. 完成第 4 节 REPL 剧本（至少剧本 A；建议 A+B）。
4. 复制签核模板并填写：
   ```powershell
   Copy-Item reports\human_signoff_template.md reports\human_signoff.md
   notepad reports\human_signoff.md
   ```
   勾选各项、选择结论、签名与日期。**请勿直接改模板**（预检重跑会刷新模板，但不会覆盖 `human_signoff.md`）。
5. 若决定修订阈值或口径：修改 `crates/pcw-verify/src/benches.rs` 中对应阈值/判定逻辑（及 `10_Verification.md` 的说明），在 `12_OpenItems.md` 决策记录新增一行（日期、决策、影响、替代方案），重跑 `verify` 并提交。
6. 提交你的签核与修订（示例）：
   ```powershell
   git add reports/human_signoff.md 12_OpenItems.md crates/pcw-verify reports
   git commit -m "docs: human acceptance sign-off"
   ```

---

## 7. 仍需人工介入/未自动化的事项（不是缺陷，是范围边界）

- **渲染/表现层（07）**：`pcw-render-host` 是只读数据流占位 crate（消费快照/增量/事件、表现层插值），**没有 GPU/窗口/相机脚本**；真实渲染由人工主攻，不在 AI 交付范围。
- **多人同步（08）**：`pcw-core::sync` 为库级权威状态机 + 单元测试（两客户端 + 重连 + v<c），尚未接入独立网络传输层；人数上限 8–16 与网络环境待你确认。
- **协议安全边界**：本地 IPC 下 `source` 字段由调用方自报、进程内信任；对外/跨机暴露前需加认证层。
- **FFRE**：仅告警占位，无物理模型（定义见 12 待定义）。
- **精度阈值**：B1/B2 偏宽松、B4 连续性阈值与 B8 度量口径为 AI 暂定草案；B2 参考解复用核心 DOPRI5，建议独立复核一次。
- **多人/最大实体数上限**：B8 仅验证了 1000 实体 × 3 零件场景；上限数值待确认。

详见 `12_OpenItems.md` 的“待定义”与“决策记录”（2026-12-28 共 14 条）。

---

## 8. 故障排查

| 现象 | 处理 |
|------|------|
| `python -m pcwtools ...` 报 `No module named pcwtools` | 设置 `$env:PYTHONPATH = "D:\PCWEngine\tools"`（或在 `tools\` 目录下运行）。 |
| `human_check.py` 报找不到 `pcw-headless` / `pcw_protocol.dll` | 运行 `cargo build --release --workspace`；或检查杀毒软件是否隔离了 `target\release\*.dll`。 |
| `verify` 退出码 2 | 表示存在 FAIL 项；看控制台输出与 `reports/verification_report.json` 中该项 `details.error`。所有基准均为确定性脚本，同一平台/提交应可重复。 |
| 中文输出乱码 | `$env:PYTHONUTF8 = "1"`；或先 `chcp 65001`。 |
| REPL 里 `record start` 报错 `must start at tick 0` | 录制只能在新会话的 tick 0 开始：退出后重新启动 REPL 再试。 |
| REPL 里 `replay` 报 `permission_denied` | 先执行 `grant state_modify`（human:repl 授权）。 |
| REPL 文件路径含空格 | 用英文双引号包住路径，例如 `record stop "D:\my folder\rec.json"`。 |
| C ABI 加载 DLL 失败（`OSError: [WinError 193]`） | Python 位数需与 DLL 一致（本仓库为 x64，需 64 位 Python）。 |
| `cargo test` 很慢 | 正常首次编译需数十秒到数分钟；之后可先用 `--fast` 跑脚本，正式签核前再完整跑一次。 |

---

## 9. 相关文件速查

| 路径 | 内容 |
|------|------|
| `reports/verification_report.md` / `.json` | 自主验收报告（B1–B8 实测、阈值草案、签核区） |
| `reports/human_check_report.md` | 最近一次 `human_check.py` 预检清单（H01–H13） |
| `reports/human_signoff_template.md` / `reports/human_signoff.md` | 签核模板 / 你填写的签核单 |
| `scripts/human_check.py` | 一键预检脚本 |
| `tools/pcwtools/` | Python 辅助包：`repl`（交互控制台）、`verify`、`summary`、`export-scenarios`、`demo-client`、`EngineClient` |
| `examples/serve_demo.jsonl`、`examples/rocket_assembly_recording.json` | 协议演示脚本、录制/回放样例（700 tick，含 2 条脚本输入） |
| `scenarios/*.json` | 10 个固化场景 |
| `06` / `08` / `10` / `12` 文档 | 协议、同步、验收、开放项的**实现附录与决策记录** |