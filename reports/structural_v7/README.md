# reports/structural_v7 — 真实核心证据（工程 A · v7 结构飞行损伤）

本目录全部内容由**真实 Rust 核心**（`pcw-core` / `pcw-headless`，非 mock）生成，`real_core: true`。
生成命令（仓库根目录）：

```powershell
cargo run -q -p pcw-core --example v7_evidence     # 生成核心 JSON + perf 日志 + UI 真实夹具
cargo build --release -p pcw-headless              # 真实 UI 使用 release 核心
& D:\app\Python312\python.exe pcw_ui\real_evidence_v7.py   # 真实核心 + 真实桌面窗口截图
```

## 核心证据（`pcw-core` 公共 API，真实 Simulation / CraftEditor / CraftEditor 存档）

| 文件 | 内容 | 关键实测值 |
|---|---|---|
| `structural_breakup_evidence.json` | 方案 A：火箭 `ctrl(0)+tank(1)+engine(2)`，统一伤害入口 `apply_damage_queue` 只毁油箱 uid=1 | 半伤 450 HP 不拆分（`assemblies=1`, 2 条边全 alive）；击杀后事件顺序 `PartDamaged×2 → PartDestroyed → Explosion → PartDamaged×2 → StructuralBreakup → ComponentSeparated`；存活组件 `{0}` 保留 id 0、`{2}` 新 id 1；断边 `0.bottom->1.top`、`1.bottom->2.top` 均 `reason_broken="evidence_destroy_tank"`；被毁油箱在 `parts[]` 留档 `destroyed:true,hp:0,assembly_id:null,assembly_id_from:0`；输运速度场误差 `2.6e-11 / 3.9e-11 m/s`；存活零件质量守恒误差 `<1e-6` 相对 |
| `free_assembly_6dof_evidence.json` | 自由集合体：半伤不拆→全毁拆分；150 m/s 下阻力项；12 m 带旋坠落 | 阻力项为负（`dv.x > g*dt`，下降加速度减小且物理有界）；坠落发出 `GroundContact` + `AssemblyCollision(b_kind="ground", b_assembly_id=null)`；`min_altitude_above_ground_m >= 0`、`penetrated_ground=false`；主油门 1.0 下自由集合体 `thrust_n=0` |
| `assembly_collision_evidence.json` | 主集合体 ↔ 停泊自由集合体 12 m/s 对撞（胶囊宽/窄相 + 顺序冲量 + 去抖 + 统一伤害入口分配） | 发 `AssemblyCollision(b_kind="assembly")`；`relative_speed_mps` / `impulse_n_s` / `point_frame_m` / `damage_hp` 全量；切向 (y,z) 动量前后一致（`tangential_momentum_diff < 1e-3` 相对量级）；自由集合体被推离；两次独立运行 `derived_after`/事件完全一致 |
| `control_loss_evidence.json` | 主控制器（uid=0）被毁 | `controlled_assembly_id=null`、`control_authority=false`；仅剩单分量 `{1,2}` 不发 `StructuralBreakup`；`SendInput` 被明确拒绝（`no controlled assembly`）；再步进 5 tick 后 `thrust_n=0`、所有 engine `thrust_n=0` |
| `determinism_evidence.json` | 90 m 坠落 + 触地碰撞 400 tick 双跑 | `state_hash`、`events_hash`、事件流字符串、`derived.assemblies` 四项完全一致 |
| `perf_v7.log` / `perf_v7.json` | 11 个集合体（1 主 + 10 自由）× 500 tick | 本次 `wall_s=0.0185`, `us_per_tick=36.9`, `alive_at_end=0` |
| `fixture_probe.json` | 真实 UI 夹具探测：宽油箱(半径 1.85 m)横向 18 m 坠落 | tick 37 真实触发 `PartDamaged→PartDestroyed→Explosion→…→StructuralBreakup→ComponentSeparated→GroundContact`，确认油箱先着地仅毁油箱，拆分出 `{2}` 引擎新集合体 |

## 真实窗口 UI 证据（`pcw-headless serve` 真实核心 + 真实桌面 QWindow，`real_core=true`）

生成脚本：`pcw_ui/real_evidence_v7.py`；输入夹具：`fixtures/crafts/structural_v7.pcwcraft.json`。

| 文件 | 内容 |
|---|---|
| `structural_v7_ui_evidence.json` | 服务状态（`真实核心飞行（v4 core）` / `EngineDriver · pcw-headless.exe`）、四项检查、事件文本、截图宽高 1750×1055、Qt 消息 `warning/error/python_exception = 0` |
| `screenshots/real_v7_damage_overlay.png` | 损伤叠加层默认关闭→F6 开启：真实核心 Derived HP（3 个零件标签 `HP 100% · 正常`），零件不再默认泛红 |
| `screenshots/real_v7_part_detail.png` | 左键点击屏幕零件：命中屏幕空间最近零件（本次 #2 发动机，`assembly_id=0`, `HP 700/700`），详情列出名称/类型/所属集合体/HP/损伤/状态/质量/控制/连接边；相机不动、选中不改控权 |
| `screenshots/real_v7_blue_ring_360.png` | 蓝色姿态环越过天顶到背半区：`theta=115° → target az=180° / el=65°`（az 翻 180°），`ringModel.heading=[0,0,1]`、`blueOk=true`、`orangeOk=true`，拖动不触发拾取（`selected_uid=-1`） |
| `screenshots/real_v7_breakup.png` | 真实核心在窗口内运行至 tick 37 触发方案 A 拆分：`StructuralBreakup` + `ComponentSeparated(#1 from #0)`；拆分后 `assemblies=[{id:0,primary,part_uids:[0],controlled,alive},{id:1,free,part_uids:[2],control_capable:false,alive}]`，`controlled_assembly_id=0` 保持；3D 场景零件 `[0,2]`（被毁油箱 #1 已移除），叠加层标签 2 个；事件面板显示真实文本（如 `集合体 #0 拆分（移除 #1，ground_impact）：#0(主,控) 零件[0] / #1 零件[2]；断边 2 条`） |

## 工程 A UI 返修真实窗口证据（`real_evidence_ui_fix.py`）

`pcw-headless` release 核心 + 真实桌面窗口 + QTest 真实鼠标事件（`QSG_RENDER_LOOP=basic`），输出 `ui_fix_evidence.json`（`ok=true`）、`ui_fix_evidence.log` 与 3 张 1750×1055 截图：

| 文件 | 内容 |
|---|---|
| `ui_fix_evidence.json` | 设计页拖动中预览/左属性/右分析/3D 手柄/selectedInfo 同步；松手后与真实核心最终值一致；飞行页同一浮窗连续 3 次拖动位置与 z 变化；布局文件落盘 | 
| `screenshots/ui_fix_design_drag_sync.png` | 真实设计页拖动半径手柄中（鼠标未松开）：左侧属性 `推进剂容量 16784.783 / 平均直径 2.45 / 干质量 1307.827`，3D 手柄 `顶半径 1.45 m / 平均直径 2.45 m`，右侧分析 `干重 2,455.4 / 湿重 19,240.2 / 容量 16,784.8` 同步 |
| `screenshots/ui_fix_design_after_release.png` | 松手后预览清除，左侧与真实核心最终值一致（`r_top_m=1.45`、`dry_mass_kg=2455.4`） |
| `screenshots/ui_fix_flight_panel_3drags.png` | 飞行页左侧 HP 浮窗（`v5_hp`）连续 3 次真实拖动后停在 `(450,160), z=15`；每次拖动均生效且 `z>=13`，高于 `viewMouse`；`layout_flight_v5.json` 已持久化 `hp` 键（无 `v5_*` 别名键） |

## 复现

```powershell
cargo test -p pcw-core -p pcw-protocol
cargo run -q -p pcw-core --example v7_evidence
cargo build --release -p pcw-headless
$env:PYTHONPATH='D:\PCWEngine'; & D:\app\Python312\python.exe pcw_ui\real_evidence_v7.py
$env:PYTHONPATH='D:\PCWEngine'; & D:\app\Python312\python.exe pcw_ui\real_evidence_ui_fix.py
```
