# PCWEngine 人工测试介入指南（HUMAN_TEST_GUIDE）

> 目的：AI 已完成 00–12 文档约定的核心库、无头进程、协议层、自主验收基准与报告（提交 `98b31a1` 起）。
> 本指南让**人工在 10–30 分钟内完成介入测试与验收签核**：一键预检 → 阅读报告 → REPL 亲手操作 → 填写签核。
>
> 当前状态：AI 自测 **B1–B8 8/8 通过**，全部自动化门禁 **H01–H14 14/14 PASS**（41 项 `cargo test`，含新增只读扩展测试），但所有阈值均为草案（`draft — pending human sign-off`），**最终通过标准由你签核**。
> 渲染/可视化/人工交互之前的所有自动化测试由 CI 执行（`.github/workflows/ci.yml`，Windows + Linux 矩阵，调用同一 `scripts/human_check.py`）；人工在 CI 绿灯后介入。
> 本次新增「第一次飞行」3D 交互 Demo（`pcw_ui/`）：自动冒烟、UI 冒烟、证据采集与 pytest 已通过，**人工交互剧本见第 4A 节**（需你亲手执行并签核帧率/观感/交互）。

---

## 0. 环境与前置条件

- 系统：Windows 10/11 x64（本机已验证；Linux/macOS 的 Rust/Python 部分同样可用）。
- 工具：Rust 工具链（`cargo` / `rustc`，已安装）；Python 3.9+（本机 3.13，仅用于预检脚本和交互式 REPL；**引擎核心为纯 Rust，不依赖 Python**）；「第一次飞行」3D UI 需 Python 3.12（本机 `py` → `D:\app\Python312\python.exe`）+ PySide6 6.12.1（`py -m pip install -r requirements.txt`）。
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
  - **H04**：`cargo test --workspace`（预期 41 项测试全部通过：pcw-core 16 + pcw-protocol 8 + pcw-render-host 2 + pcw-verify 场景集成 15）。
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

## 4A. 「第一次飞行」3D 交互 Demo 人工剧本（本次交付，约 10 分钟）

> 架构：Python UI（`pcw_ui/`，PySide6 6.12.1 + Qt Quick 3D）只读消费 + 操作端；物理权威为 Rust `pcw-headless serve`（`pcw/1`，UI 的 `source` 固定 `human:pcw_ui`）。**UI 不做物理计算，HUD 数字全部来自引擎 Derived/State/Events。** 架构/决策见 `12_OpenItems.md` 2026-12-28 决策行与 `06_AIAgent_Protocol.md` 只读扩展附录；启动/交互速查阅 `README.md` 首飞章节。

### 4A.1 启动前自动复核（无需人工观察，1–2 分钟）
```powershell
cd D:\PCWEngine
py -m pytest pcw_ui/tests                                   # 预期 8 passed（模型/坐标/相机/拾取/自动冒烟/driver/UI 冒烟）
py -m pcw_ui.smoke --report reports\first_flight\auto_smoke.json   # 无界面自动冒烟；"ok": true
.\scripts\run_ui.ps1 --ui-smoke --screenshot reports\first_flight\smoke_prelaunch.png   # UI 冒烟：窗口/握手/3 零件节点/截图
```
无界面自动冒烟 A 的验收断言（`pcw_ui/smoke.py`，直接走 `pcw/1`）：tick 0 发 `throttle=1.0`、步进 600 tick（30 s）→ 出现 `EngineIgnition`；`landed=false`；30 s 末高度 **4986.20 m**（>1000 m）；总质量/推进剂每 100 tick 采样严格单调下降，消耗 532.03 kg 与 Isp=345 s 理论值一致；节流归零后 `thrust_n=0`、`mass_flow_kg_s=0`、`engine_active=false`，继续 3 s 速度 351.35→321.94 m/s（不再加速）。

### 4A.2 一键启动与人工操作剧本（验收 B）
1. **启动**：`cd D:\PCWEngine; .\scripts\run_ui.ps1`（脚本会在 `target\release\pcw-headless.exe` 缺失或 Rust 源码更新时自动 `cargo build --release -p pcw-headless`；也可手动 `py -m pcw_ui`）。等待窗口出现（默认 1440×900，最小 1280×800；可拖动缩放窗口）。
2. **观察初始场景**：应看到深色天空/地平线、地面网格、带火焰槽/警示边/塔架的混凝土发射台，以及台面上直立的三件式火箭：**顶部控制舱（白灰圆柱 + 红橙锥顶）、中部燃料储罐（较细白灰圆柱 + 两条橙红环带）、底部液体发动机（灰舱体 + 橙红钟形喷管）**。左侧遥测应显示 T+≈00:0x、高度 2.0 m、垂直速度 +0.00 m/s、总质量 3,060.0 kg、推进剂 1,140.0 kg (100.0%)、节流阀 0.0%、推力 0.00 kN、引擎状态 关机、着陆状态 已着陆（在台）；右上事件日志出现 T+00:00.1 接触/落地/着陆；右下零件信息卡为“未选择零件”。右上角显示“引擎在线 · rocket_first_flight”和 FPS。
3. **相机观察（Juno 风格）**：
   - 按住**右键**拖动：环绕火箭与发射台（上下俯仰有限位，左右不限）；
   - 按住**中键**拖动：平移观察焦点；**滚轮**：朝光标位置缩放（靠近/远离）；
   - 左键**双击**火箭或按 `F`：聚焦火箭并开启跟随（按钮显示“跟随视角：开”）；按 `H` 或点“视角重置”回到默认视角；
   - 停顿/操作时视角应有平滑阻尼；发射后跟随视角随火箭上升并仍能看到地面/地平线参照。
4. **选择零件与信息卡**：鼠标移到控制舱/储罐/发动机上，零件应悬停高亮（冷色混光）；左键单击储罐，右侧信息卡显示“燃料储罐 · Fuel Tank S”，类别 燃料（fuel）、干质量 120.0 kg、当前质量 1,020.0 kg、推进剂 900.0 / 900.0 kg（100.0%）、发动机 —（非发动机部件）；单击控制舱可看到控制舱当前质量/推进剂（起飞后会随核心分配消耗变化）；单击发动机可看到发动机 Chem-M、推力 60.0 kN、Isp 345.0 s；**点击空白处（天空/地面）**取消选中，标题恢复“未选择零件”。选中零件时其颜色应高亮为暖黄色。
5. **点火 / 拉满节流**：点击底部橙色「点火 / 发射」按钮，或按 `空格`，或把节流滑块拖到 100%（按 `X`/`Shift` 每次 +10%，`Z`/`Ctrl` 每次 −10%）。预期：
   - 节流阀变为 100%，推力 **60.00 kN**，推重比约 **2.0–2.1**，引擎状态变为“工作中”（橙色），尾焰出现在喷管下方（橙/黄/白三层锥形焰 + 喷口亮球，强度随推力）；
   - 状态从“已着陆（在台）”变为“飞行中”，事件日志新增 **发动机点火 · Chem-M**、**火箭离台，开始上升**（约在点火后数秒内，T+ 取决于你操作时机）；
   - 高度持续增加、垂直速度与总速度由 0 开始上升（1× 实时下 30 s 末可达约 4.9 km/351 m/s；可切 5×/10× 加速观察）；总质量与推进剂余量从 3,060.0/1,140.0 kg 开始单调下降；左侧进度条同步缩短；
   - 相机若处于跟随模式，火箭上升时视角随动并可见地面/地平线。
6. **节流归零观察熄火**：把滑块拖回 0%，或按 `Z`/`Ctrl` 连续减到 0%。预期：节流阀 0.0%，推力 **0.00 kN**，推重比 0.00，引擎状态回到“关机”，**尾焰立即完全消失**；事件日志出现 **发动机关机 · Chem-M**；推进剂与质量不再下降；随后垂直速度/总速度由上升转为下降（不再加速）。把节流再拉回 50% 可看到推力约 30 kN、尾焰变短变细且引擎重新点火（真实核心驱动）。
7. **暂停 / 继续 / 时间倍率**：点顶栏「暂停」（或 `P`），T+、tick 与火箭位置应冻结（遥测不再刷新），暂停按钮显示“▶ 继续”；再点“继续”从原 tick 继续，不丢步、不出现负时间。顶栏 `1×/2×/5×/10×/50×`（或按键 `1`–`5`）切换倍率：T+ 与高度推进速度随倍率成比例加快，物理轨迹/事件顺序不变。
8. **重置任务**：点顶栏「重置任务」（或 `R`）。预期：旧 `serve` 子进程终止、按同一场景启动新会话（证据中 generation 由 0 变 1），T+ 回到约 00:00.x、tick≤几、高度 2.0 m、垂直速度 0、总质量 3,060.0 kg、推进剂 1,140.0 kg (100.0%)、节流 0.0%、推力 0.00 kN、引擎 关机、事件日志清空/重新出现地面接触与着陆；随后再次点火应可复现同样的起飞。
9. **记录帧率与观感**：观察右上角 FPS 显示，在 1× 空闲与点火上升阶段各记录 5–10 秒的最小/最大/大致平均范围；本机自动采集窗口内容 1440×900（DPR 1.25）实测空闲 27–56 FPS（平均 51.3，最低值出现在采样窗口启动/重置瞬时）、上升阶段 45–64 FPS（平均 60.7）（见 `reports/first_flight/measurements.md`；以你机器现场显示为准）。同时确认：中文无乱码/截断、面板不遮挡火箭默认视角、窗口缩放后布局仍可用、无控制台报错。

### 4A.3 交付证据（验收 C）
- 截图（`reports/first_flight/`）：`01_prelaunch.png`（发射前）、`02_liftoff.png`（点火离台后，可见尾焰与遥测）、`03_hud_selected_part.png`（选中储罐/信息卡/事件日志）、`04_engine_cutoff.png`（节流归零熄火无尾焰）、`05_telemetry_closeup.png`（遥测 HUD 特写）、`smoke_prelaunch.png`（UI 冒烟截图）。
- 数据：`reports/first_flight/measurements.md`（自动采集的分阶段实测表）与 `auto_smoke.json`、`evidence.json`。
- 复现命令：`py -m pcw_ui --evidence-dir reports\first_flight`（需可交互桌面会话；会真实点火到 >150 m、选中储罐、节流归零并重置，约 15–25 秒）；`py -m pcw_ui --ui-smoke --screenshot reports\first_flight\smoke_prelaunch.png`。
- 证据实测摘要（2026-12-28 本机，1× 实时；精确值见 `measurements.md`）：
  - 发射前 tick 31（T+1.55 s）：高度 2.0 m、质量 3,060.0 kg、推进剂 1,140.0 kg、推力 0、landed=true；
  - 上升至 >150 m（tick 176 / T+8.80 s）：高度 164.6 m、垂直速度 57.17 m/s、总速度 57.17 m/s、质量 2,959.8 kg、推进剂 1,039.8 kg（91.2%）、推力 60.00 kN、TWR 2.07、引擎 工作中、landed=false；事件日志含 **发动机点火 · Chem-M** 与 **火箭离台，开始上升**（均 T+3.2 s）；选中储罐时（tick 185 / T+9.25 s）高度 191.6 m、速度 61.89 m/s、质量 2,951.8 kg、推进剂 1,031.8 kg；
  - 节流归零后（tick 196 / T+9.80 s）：高度 224.7 m、速度 57.50 m/s、推力 0.00 kN、引擎 关机、尾焰隐藏，事件日志含 **发动机关机 · Chem-M**（T+9.3 s）；
  - 重置后：generation 1、tick 5（T+0.25 s）、高度 2.0 m、质量 3,060.0 kg、推进剂 1,140.0 kg、引擎 关机、landed=true，复现初始状态。

### 4A.4 人工验收记录建议
在签核单/issue 中记录：启动是否一键成功；三件可见性与观感；相机四类操作与跟随/重置；三件零件信息卡；点火/节流/熄火/暂停/倍率/重置逐项是否通过；实测 FPS 范围；任何渲染/交互/数据不一致（附截图与 `measurements.md` 对照）。自动冒烟和 UI 冒烟已由 AI 验证；**人工剧本未通过前不宣称人工验收完成**。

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

- **渲染/表现层（07）**：`pcw-render-host` 仍是只读数据流占位 crate；第一次飞行 3D 交互 Demo 的渲染/表现层已由 AI 用 Python（`pcw_ui/`，PySide6 + Qt Quick 3D）实现并通过自动冒烟/截图，归属修订见 `12_OpenItems.md`；后续更复杂渲染（行星尺度、复杂网格、大量粒子）可迭代或替换 `SceneView` 后端，仍欢迎人工主导观感与美术迭代。
- **「第一次飞行」人工剧本**：第 4A 节需人工执行并记录观感/实测帧率；未实现的非目标（VAB 拖拽装配、分级/分离、轨道地图、录制回放 UI、复杂美术资产、多人）见 `12_OpenItems.md` 后续路线边界。
- **多人同步（08）**：`pcw-core::sync` 为库级权威状态机 + 单元测试（两客户端 + 重连 + v<c），尚未接入独立网络传输层；人数上限 8–16 与网络环境待你确认。
- **协议安全边界**：本地 IPC 下 `source` 字段由调用方自报、进程内信任；对外/跨机暴露前需加认证层。
- **FFRE**：仅告警占位，无物理模型（定义见 12 待定义）。
- **精度阈值**：B1/B2 偏宽松、B4 连续性阈值与 B8 度量口径为 AI 暂定草案；B2 参考解复用核心 DOPRI5，建议独立复核一次。
- **多人/最大实体数上限**：B8 仅验证了 1000 实体 × 3 零件场景；上限数值待确认。

详见 `12_OpenItems.md` 的“待定义”与“决策记录”（2026-12-28 共 24 条，含本次第一次飞行 6 条）与“后续路线（本期不实现，仅定义边界）”。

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
| `reports/human_check_report.md` | 最近一次 `human_check.py` 预检清单（H01–H14） |
| `reports/human_signoff_template.md` / `reports/human_signoff.md` | 签核模板 / 你填写的签核单 |
| `scripts/human_check.py` | 一键预检脚本 |
| `tools/pcwtools/` | Python 辅助包：`repl`（交互控制台）、`verify`、`summary`、`export-scenarios`、`demo-client`、`EngineClient` |
| `examples/serve_demo.jsonl`、`examples/rocket_assembly_recording.json` | 协议演示脚本、录制/回放样例（700 tick，含 2 条脚本输入） |
| `scenarios/*.json` | 10 个核心导出固化场景（`index.json`）+ 新增 `scenarios/rocket_first_flight.json`（UI 首飞场景，不属于核心导出列表） |
| `pcw_ui/`、`scripts/run_ui.ps1`、`requirements.txt` | 第一次飞行 3D 交互 Demo（PySide6 + Qt Quick 3D）、一键启动脚本、Python 依赖 |
| `reports/first_flight/` | 首飞证据：截屏、`measurements.md`、`evidence.json`、`auto_smoke.json` |
| `06` / `08` / `10` / `12` 文档 | 协议、同步、验收、开放项的**实现附录与决策记录** |