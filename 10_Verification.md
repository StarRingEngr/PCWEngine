# 10 精度验收基准（草案）

## 原则
- 业余级模拟器，非工程级；短期不发散。
- 基准可执行、可复现、AI 自主跑。

## 草案场景
1. 轨道传播 24h：位置误差 < 1% 轨道半径（待校准）。
2. 再入弹道：落点偏差 < 5%（待校准）。
3. 能量/质量守恒：相对误差 < 1e-3（待校准）。
4. 参考系切换：状态连续，无跳变。
5. 相对论速度上限：v < c 硬约束成立。
6. 固定步长：加速下步长序列不变，无丢步。
7. 回放确定性：哈希一致。
8. 4GB 预算：基准场景内存峰值达标。

## 流程
- AI 自主运行基准，产出报告。
- 人工签核阈值与通过标准。
- 阈值修订记录到 12_OpenItems.md。

---

## 实现附录：自主测试结果（AI 自测，2026-12-28）

> 状态：**AI 自测 8/8 通过；全部阈值仍为草案，最终通过标准待人工签核。**

### 运行方式与产物
- 构建：`cargo build --release -p pcw-headless`
- 运行：`target/release/pcw-headless.exe verify --out reports`（或 `PYTHONPATH=tools python -m pcwtools verify`）
- 产物：`reports/verification_report.md`、`reports/verification_report.json`（机器可读，含每项 details 与耗时）；`scenarios/*.json`（10 个固化场景，由 `pcw-headless export-scenarios` 生成）；`examples/serve_demo.jsonl`、`examples/rocket_assembly_recording.json`（录制/回放样例）。
- 报告字段：每项含 `code/id/name/metric/value/unit/threshold/comparator/threshold_status("draft — pending human sign-off")/passed/details/duration_ms`；顶层含 `draft_thresholds: true`、`passed_all`、`passed_count/total_count`、`generated_utc`。

### 汇总（本次运行）
| 项 | 基准 | 指标 | 实测（release，Windows x86_64） | 草案判定 | AI 自测 |
|----|------|------|----------------------------------|----------|---------|
| B1 | 轨道传播 24h | 位置误差 / 轨道半径 | 7.45e-8（0.505 m / 6771 km） | < 0.01 | PASS |
| B2 | 再入弹道落点偏差 | 落点距离相对偏差 | 2.27e-5（0.047 km / 2069.5 km） | < 0.05 | PASS |
| B3 | 能量/质量守恒 | max(能量、质量、火箭方程 Δv 相对误差) | 1.11e-4（Δv 1.11e-4；质量 3.1e-14；能量 2.4e-10） | < 1e-3 | PASS |
| B4 | 参考系切换连续性 | 位置连续误差（及速度误差） | 0 m（0 m/s），Earth→Moon，tick 19 | ≤ 1e-5 m 且 ≤ 1e-9 m/s | PASS |
| B5 | 相对论速度上限 | 最大观测 v/c | 0.999999999999（SpeedClamped 事件 401 次） | < 1 且钳制事件 ≥ 2 | PASS |
| B6 | 固定步长 | 步长序列不一致计数 | 0（2000/2000 tick，step_digest 一致，domain_steps 一致） | == 0 | PASS |
| B7 | 回放确定性 | 回放不一致计数 | 0（5001 检查点 × 2 次回放，4 条命令） | == 0 | PASS |
| B8 | 4GB 内存预算 | 峰值工作集 | 204.87 MiB（1000 实体 × 3 零件，1000 tick） | ≤ 4096 MiB | PASS |

### 各基准实现说明（阈值与度量口径）
1. **B1**：400 km 圆轨道，RK4，dt_core=10 s，8640 tick（24 h）；参考解为解析二体开普勒传播。`value = |r_sim − r_ref| / |r0|`。草案阈值 <1% 很宽松；是否收紧到 km 级待人工签核。
2. **B2**：再入初值 120 km、7800 m/s、航迹角 −2°，指数大气 ρ=1.225·exp(−h/7200)（h>200 km 取 0，h<0 取海平面值），阻力系数 β=m/(C_d A)=300 kg/m²，地球自转速率置 0；`dt_core=0.02 s`。参考解用 DOPRI5（rtol 1e-11、atol 1e-9）分段 0.25 s 积分并二分到 r=R_EARTH；落点用 `atan2(y,x)·R_EARTH` 与核心 `GroundImpact.position_body_frame_m` 比较。核心飞行 494.96 s、参考 494.79 s；落点距离 2069.46 km vs 2069.51 km。注：参考解复用核心 DOPRI5 适配器，属残余风险（见 12 决策记录）。
3. **B3**：(a) 椭圆轨道（rp=7e6 m、e=0.2、dt=10 s、24 h）比机械能相对误差；(b) `rocket_burn_scenario`（60000 N、Isp 345 s、g0=9.80665、初质量 1000 kg，无轨道域）燃烧 20 s（dt=0.01 s）的推进剂消耗相对误差与 Δv 相对齐奥尔科夫斯基公式误差；取三者最大。
4. **B4**：地月 SOI 切换（N 体引力源，含间接项），核心上报 `FrameSwitch` 事件的距离/速度连续性误差（平移惯性系精确变换）；要求切换后实体确实位于 Moon 参考系。新增阈值数值（1e-5 m / 1e-9 m/s）为 AI 暂定草案，待人工确认。
5. **B5**：先用 `SetState` 把速度设为 1.5c 验证步进后 <c；再持续满推力 400 tick 尝试加速，统计最大 v/c 与 `SpeedClamped` 事件数；要求 max < 1、到达钳制区且钳制事件 ≥ 2。目标上限 `C_LIMIT = 0.999999999999·c`。
6. **B6**：同一 `fixed_step_multi_domain` 场景（dt=1 s，propulsion/orbit/thermal 的 step_ticks=1/1/3，2500 kg）跑 2000 tick 两次：A 为 1× 无预算；B 请求 1000× 且 `per_tick_budget_us=1e-6` 强制触发预算降倍率。校验 tick 数、executed/dropped（dropped 必须 0）、`step_digest`、各域 step 计数、`state_hash` 全部一致，并验证 B 确实被降速（实测降到 min 0.001，2000 次超限）。说明：固定步长与步长序列由实现保证——`dt = step_ticks·dt_core`，墙钟只影响每 tick 间隔。
7. **B7**：5000 tick 脚本（tick 0 满推力；100 throttle 0；140 throttle 1 + pitch 0.1；300 `ScheduleEvent(tick=500,"ScriptedMarker")`；1200 throttle 0），`checkpoint_interval=1`；录制后连续两次 `replay_recording`，比较全部 5001 检查点的 state/events 哈希、最终哈希与录制的最终哈希，并校验脚本事件被记录 1 次。结果 `mismatches=0`、`commands_applied=4`。
8. **B8**：1000 个带 3 零件的 vessel 实体（`memory_budget_scenario`，dt=2 s，history max_frames=24、interval 20），`RecordStart(checkpoint_interval=100)` 后跑 1000 tick（实测 0.99 s 墙钟）；峰值工作集在 Windows 用 `GetProcessMemoryInfo(PeakWorkingSetSize)`（Linux 回退 `/proc/self/status` VmHWM），为**整个验证进程**的峰值（非单场景独立进程），204.87 MiB ≤ 4096 MiB；并校验实体 1000、零件 3000、历史 24 帧、检查点 11。

### 通过标准与签核
- [ ] 人工确认 B1–B8 阈值数值与度量口径（尤其 B4 新增连续性阈值、B8 度量口径、B2 参考解独立性）
- [ ] 人工确认是否收紧宽松阈值（B1、B2）
- [ ] 人工确认渲染/表现层验收（不在本报告范围，见 07）
- 签核人：__________  日期：__________
- 修订记录请写入 `12_OpenItems.md` 决策记录。

### 人工介入复跑与签核入口（2026-12-28 追加）
- 一键预检：`python scripts\human_check.py`（`--fast` 可跳过 cargo test）→ 逐项检查并生成 `reports/human_check_report.md` 与 `reports/human_signoff_template.md`；预检同时刷新本报告的 md/json。
- 交互式人工体验：`$env:PYTHONPATH="D:\PCWEngine\tools"; python -m pcwtools repl --scenario scenarios\rocket_assembly_launch.json`（权限拒绝→人工授权→改状态→审计；录制→回放）。
- 详细步骤、预期现象与故障排查见根目录 `HUMAN_TEST_GUIDE.md`；签核时复制模板为 `reports/human_signoff.md` 填写并提交。