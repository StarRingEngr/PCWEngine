# PCWEngine UI v2 · 验收清单与证据索引（CHECKLIST）

- 任务书：`agent_docs/02_ui_layer.md`（v2）；设计文档：`docs/UI_DESIGN.md`（v2.0）
- 证据目录：`reports/ui_redesign/v2/`（v1 目录 `reports/ui_redesign/` 顶层 15 个文件未改动）
- 最近一次完整生成：2026-12-29（`python -m pcw_ui --evidence-dir reports/ui_redesign/v2` → **69/69 checks PASS，all_pass=true，15 张截图**）
- 自动化测试：`python -m pytest pcw_ui/tests -q` → **115 passed**（`pytest_final.txt`；按文件：timeline 21、input_map 18、attitude_gizmo 16、plume_model 16、geometry 15、model_and_render_math 19、engine 5、ui_smoke 5，共 115）
- 数据来源：全部来自真实核心 `target/release/pcw-headless.exe` 与默认原生包 `fixtures/crafts/new.pcwcraft.json`；无 mock、无占位数据；legacy 场景 `scenarios/rocket_first_flight.json` 兼容路径独立验证。

---

## 1. 任务书 §14 验收清单（12 项）

| # | 验收项 | 结果 | 证据 / 实测 |
|---|---|---|---|
| 1 | **相机**：20 Hz 核心快照 + 60 Hz 渲染，同一插值位姿，飞行/加速/点火无阶梯抖动；默认无正弦 shake；合成与实测通过 | PASS | `measurements.md` §2：合成 4 s/240 帧，v2 锚点残差 std **0.000 px**（对照 v1 式 20 Hz 保持+指数平滑 4.853 px），相对 60 Hz 真值跟踪误差 mean 0.028 px / max 0.222 px（对照 6.016 / 16.109 px）；§2b：真实首飞上升段 222 采样，锚点像素 std **0.0 px**、`cur_target − render_pos` 偏移 std ≤ 4.5e-05 m、相机 yaw 32.0°/pitch 10.5°/dist 21.672 m 恒定；checks：`camera_synthetic_under_0_5px`、`flight_camera_rigid_anchor`。`UiSettings.options.camera_shake` 默认 false（`test_input_map.py`、`test_model_and_render_math.py` 抖动测试：默认 pose 不抖、显式开启才抖） |
| 2 | **键鼠**：W/S/A/D/Q/E 持续输入改目标、松开保持；Shift/Ctrl、Z/X、Space、Tab、F/R；左键拖环/拖空环绕/点击选择/右键环绕/中键平移/滚轮缩放；可改键、冲突检测、持久化；失焦清空 | PASS | `measurements.md` §3：W→核心仰角 90→76.5°（低头），6 次 auto-repeat 全 ignored，松键回 0；D→核心目标 Δ(−5.61°, −8.63°)，A→Δ(+5.61°, +8.63°) 精确回位；Q→roll 目标 6.0°；X/Z→节流 0/1，Ctrl 按住→0.774 松手保持；`focus_lost` 清零 stick；改键 T 持久化、冲突被拒（占用 `W`）、恢复默认 `S`；半径系数越界 9.9→钳制 1.0。checks：`key_W_sets_pitch_stick`、`key_autorepeat_ignored`、`key_W_hold_drives_core_target`、`key_release_centers_stick`、`key_D_yaw_right_drives_core_target`、`key_A_yaw_left_reverses`、`key_Q_roll_stick`、`throttle_keys_X_Z_Ctrl`、`focus_loss_clears_held_keys`、`ascent_yaw_input_reaches_core`、`rebind_capture_flow`、`rebind_conflict_rejected`、`rebind_persisted`、`rebind_reset_defaults`、`settings_switches`、`camera_orbit_drag`。鼠标路由代码：`controller.mousePress/Move/Release/Wheel/DoubleClick`（左/右键空白=orbit，中键=pan，滚轮=zoom，双击=重置视角，左键点击=拾取）。`test_input_map.py`（18 项）覆盖映射/自动重复/失焦/持久化/损坏回退 |
| 3 | **双环**：围绕箭体橙/蓝 3D 环可见、比例合理、随箭体与透视正确；拖橙改方位、拖蓝改俯仰；不误转相机/不误选零件；天顶与 0–360 跨边界稳定；手柄与核心目标同步；Tab 可隐藏 | PASS | 截图 `03_prelaunch.png`（双环在箭体周围，蓝环屏幕正圆 r≈270 px、橙环透视椭圆）、`04_ring_drag.png`（橙手柄拖至 59.1°、提示条「拖动 橙环 → 目标方位 Az 59°」）。`measurements.md` §4：拖拽中相机 yaw 32.00→32.00 / pitch 10.50→10.50 / dist 21.67→21.67 不变、选中不变；松开后核心 `azimuth_deg=59.0625`；蓝环拖至 0.62R → 核心 `elevation_deg=38.316`（几何预期 asin(0.62)=38.32°）；拖回后核心 (360°, 90°)。checks：`prelaunch_rings_visible`、`ring_hover_orange`、`ring_press_starts_drag`、`ring_dragging_state`、`ring_drag_does_not_orbit_camera`、`ring_drag_does_not_change_selection`、`ring_orange_release_commits_target`、`ring_hover_blue`、`ring_blue_drag_starts`、`ring_blue_drag_sets_elevation`、`ring_blue_release_commits_elevation`、`design_rings_hidden`。`test_attitude_gizmo.py`（16 项）：投影/半径/往返/天顶退化/128 段/蓝环正圆/橙环椭圆/隐藏淡出/命中优先级/射线-平面 0.05°/跨 0° unwrap/水平回退/asin ±90 夹紧 |
| 4 | **Stage**：默认载具 Space 一次→第 0 级点火升空；再按→第 1 级关机+开伞并产生视觉/事件/Stage 更新；分级时间线/分析数字来自核心；无旧「点火/关机切换」；开伞后下降不越权 | PASS | 截图 `05_liftoff.png`（T+00:22.1 上升 1.3 m，120.8 kN / TWR 1.46，StageDock「激活下一级 · 第二级 / Space」，事件 点火 + 离台）、`06_ascent.png`（33.7 m、+17.2 m/s、推进剂 6,219 kg、下一级第二级）、`07_stage1_parachute.png`（72.6 m、−1.6 m/s、推力 0 N、伞衣展开、事件 分级激活·第 2 级 + 分级计划完成、StageDock「分级完成」）。checks：`space_ignites_stage1`、`space2_cuts_engine_and_deploys_parachute`、`space2_stage_completed`、`events_stream_has_stage_events`、`reset_returns_to_standby`。`test_engine.py`（5 项，真实 exe）：点火/关机/伞/事件集合/reset 新 generation |
| 5 | **飞控显示**：显示核心 `attitude_target`、误差角、摆管偏角/饱和；默认载具可受控转向并保持姿态；UI 不自算四元数/飞控 | PASS | 截图 `06_ascent.png` 右面板「姿态/飞控：目标方位 Az 8.3° / 目标仰角 El 78.0°」，左面板「手动操纵」三轴条与核心一致；`measurements.md` §7 遥测表含 姿态误差 8.72°、摆角 p/y 0.02/0.98；`flightData` DTO 直接读取 `derived.attitude_target / attitude_error_deg / actuators`；`test_engine.py::test_native_stick_and_attitude_target_commands`；`test_model_and_render_math.py` 源码检查确认 UI 不实现飞控/物理。缺失字段显示「—」（legacy 见第 11 项） |
| 6 | **质量**：设计模式总览、零件列表、详情、Stage 分析中的质量/推力/Δv 全部来自核心，逐件之和=总重，不再出现 600/120/550/780/80 | PASS | `measurements.md` §8：总览 湿重 8,475 / 干重 2,075 / 推进剂 6,400 kg（容量 6,400）/ 总推力 120.8 kN（海平面）·130.0 kN（真空）/ TWR 1.45 / Δv 4,002 m/s，数据来源「核心 craft_analysis」；零件：950 + 65 + 6,820 + 560 + 80 = **8,475 kg** = 总重；选中储罐·中：干 420 / 推进剂 6,400 / 容量 6,400 / 湿 6,820（来源 `核心 craft_analysis.parts`）；Stage1 湿重 8,475 kg / 真空推力 130.0 kN / Δv 4,002 m/s，Stage2 湿重 2,075 kg（干重）/ Δv 0。截图 `01_design_mode.png`、`09b_help.png`。checks：`design_overview_present`、`design_stages_from_core`、`design_part_selected` |
| 7 | **设计模式**：四主分组与属性折叠组由 `property_schema`/分析数据驱动；选中/高亮/切换正常；只读无假按钮；1280×720 / 1920×1080 不重叠不裁切 | PASS | 截图 `01_design_mode.png`（三栏：零件栈 5 件 / 3D 演播棚 / 检查器：载具总览 + 选中部件 + 分级分析/计划 + 环境）、`02_design_part_selected.png`（点选 3D 燃料箱：列表高亮 + 悬浮标签「储罐·中 第 1 级 · 6,820 kg · fuel_tank_medium」+ 检查器质量卡 420/6,400/6,820 kg + 属性组 基础(1 展开)/结构(3 展开)/推进(1 展开)/气动(2 折叠) + 「核心 part_catalog.property_schema」）、`10_layout_1280x720.png`、`11_layout_1920x1080.png`。`measurements.md` §9：1280×720 ok、narrow=1、panelW=264；1920×1080 ok、narrow=0、panelW=292。checks：`design_mode_active`、`design_rings_hidden`、`design_click_picks_part`、`design_advanced_group_default_collapsed`、`flight_mode_restored`、`layout_1280x720`、`layout_1920x1080`。检查器为只读（无编辑控件/无假按钮） |
| 8 | **模型**：五件默认载具按接口表无缝衔接（geometry check 通过）；无穹顶环缝、无装饰性梯子/警示条/假管线/方块塔；近景截图与自动检查一致；旧缓存不复用 | PASS | `measurements.md` §6：4 个渲染件 `bbox_err_mm x=0.000 y=0.000 z=0.000` 全 PASS；3 个接口 `parachute_canister→capsule_mk2`（z −3.5795，r 0.35/0.35，Δz 0.000 mm，gap 0.000 mm，coverage 100%）、`capsule_mk2→fuel_tank_medium`（z −0.6795，r 1.0/1.0，0.000/0.000/100%）、`fuel_tank_medium→engine_chem_m2`（z 2.8205，r 0.9/0.9，0.000/0.000/100%）；`RESULT: PASS`。checks：`geometry_check_pass`、`geometry_all_parts_exact`、`geometry_interfaces_sealed`。`test_geometry.py`（15 项）：接口表/包围盒/声明半径=实体截面/截面半径/确定性网格/默认包 PASS/错位错径能检出/缓存键含 GEOMETRY_VERSION/adapter 3 参。发射场仅：地面、圆形发射台（墩+钢甲板+蓝环）、塔架立柱（`site_shapes`，截图 `03_prelaunch.png`） |
| 9 | **尾焰**：无固定橙锥；点火/升空/中段/真空对比显示过膨胀收缩+钻石、设计近似柱状、欠膨胀扩散变淡；油门/关机响应正确；颜色按推进剂区分；低空烟尘、高空/真空无烟；性能达标 | PASS | 条带 `08_engine_plume_altitude_strip.png`（4 联：海平面过膨胀 pₑ/pₐ=0.72、长度 3.5 m、半角 3.7°、不透明度 0.95、钻石 3、烟 0.42；设计高度 1.00、4.1 m、6.0°、0.92、0 钻石；中空 20 km 14.57、8.6 m、24.8°、0.54；真空 10000、16.3 m、55.0°、0.14、烟 0）；`measurements.md` §5 表（含 40 km）；首飞核心实况 exit_p=72,861 Pa / ambient_p=101,251 Pa → ratio 0.72 → overexpanded、长度 3.52 m、钻石 3。checks：`plume_visible_after_ignition`、`plume_sea_level_overexpanded`、`plume_design_regime`、`plume_mid_underexpanded`、`plume_length_monotonic`、`plume_half_angle_monotonic`、`plume_opacity_falls_in_vacuum`、`plume_diamonds_only_near_sl`、`plume_all_finite`、`plume_throttle_scales`、`plume_cutoff_hides`、`plume_envelope_fades`、`plume_envelope_release_decays`。`test_plume_model.py`（16 项）。截图 `05_liftoff.png`、`06_ascent.png`。FPS 见第 12 项 |
| 10 | **界面**：中文清晰、无中英堆叠、面板无大片空洞/遮挡、控件状态完整；设计/飞行风格统一而功能区分明确；JNO 仅参考未照搬 | PASS | 截图 `01`–`11b`、`legacy_first_flight.png`：顶栏统一品牌 + 模式切换；设计模式石墨三栏（演播棚背景），飞行模式深空玻璃 HUD（发射场 + 双环）；`02_design_part_selected.png` 选中态、`09_settings_help.png` 设置弹层（改键捕获/恢复默认/开关/滑条/配置文件路径）、`09b_help.png` 帮助弹层（键位表 + 鼠标/相机 + 双环 + 模式说明）；语言全中文，属性 key 仅在零件列表副行以等宽小字作技术标识；`Theme.qml` 语义色 token（`test_model_and_render_math.py` 断言）。界面形态为 PCWEngine 自有（设计/飞行双模式、双环、分级 Dock、遥测/数据组），未复用任何现成游戏资产或版式 |
| 11 | **解耦与回归**：未修改核心/格式/夹具/场景/他人文档；UI 不解析 XML、不算物理/飞控/Stage；pytest、smoke、evidence 全过；旧场景仍能启动；核心字段缺失优雅降级并在汇报说明 | PASS | 目录检查：2026-12-29 当天修改文件仅位于 `pcw_ui/**`、`docs/UI_DESIGN.md`、`reports/ui_redesign/v2/**`（`reports/ui_redesign/` 顶层 v1 15 个文件 LastWriteTime 未变）；`test_model_and_render_math.py` 源码检查：UI 模块不出现 XML 解析（`ElementTree`/`minidom`/`lxml`/`JNO` 解析）；`test_ui_smoke.py::test_ui_smoke_legacy_scenario_still_loads_without_core_stage_plan`：legacy `scenario` 3 件渲染、双环隐藏且说明含 `attitude_target`、分级「分级完成 / 该载具没有分级计划」、无 load_error/qml_error；截图 `legacy_first_flight.png`。pytest **115 passed**；evidence **69/69**；`--ui-smoke` 11/11 checks（`test_ui_smoke.py` 3 组子进程） |
| 12 | **文档与报告**：`docs/UI_DESIGN.md`、`reports/ui_redesign/v2/CHECKLIST.md`、`measurements.*`、全部截图和测试输出齐全 | PASS | `docs/UI_DESIGN.md` v2.0（14 章）；本文件；`measurements.json` / `measurements.md`；`pytest_final.txt`；`evidence_console.txt`；15 张 PNG |

---

## 2. 关键实测数字（摘自 `measurements.md`，均来自最近一次完整运行）

| 指标 | 数值 |
|---|---|
| 启动到首帧可交互 | 3,202 ms（进程启动 + 核心握手 + catalog/craft_analysis/stage_plan 查询 + QML 加载） |
| FPS 待机（静止，双环 + 全 HUD） | 62.6 |
| FPS 点火/离地（尾焰 + 烟 + 相机跟随） | 82.1 |
| FPS 上升段（尾焰 + 输入 + 遥测刷新） | 99.7 |
| FPS 关机 + 降落伞（伞衣 + 下降） | 59.2 |
| 合成相机：v2 锚点残差 std / 峰峰 | 0.000 px / 0.000 px |
| 合成相机：对照（20 Hz 保持 + 指数平滑）残差 std / 峰峰 | 4.853 px / 16.335 px |
| 合成相机：v2 对 60 Hz 真值跟踪误差 mean / max | 0.028 px / 0.222 px（0.001 m / 0.004 m） |
| 真实首飞相机锚点像素 std / `cur_target−render_pos` std | 0.0 px / [0.0, 4.5e-05, 0.0] m |
| 双环拖拽：相机 yaw/pitch/dist 变化 | 32.00→32.00 / 10.50→10.50 / 21.67→21.67（零变化） |
| 几何：4 件 bbox_err max / 3 接口 Δz、gap、coverage | 0.000 mm / 0.000 mm、0.000 mm、100.0% |
| 压比：海平面 0.711 / 设计 1.000 / 20 km 14.4 / 40 km 240 / 真空 10000 | 长度 3.50 / 4.08 / 8.61 / 13.40 / 16.32 m；半角 3.6 / 6.0 / 24.7 / 44.4 / 55.0°；不透明度 0.95 / 0.92 / 0.55 / 0.15 / 0.14；钻石 3 / 0 / 0 / 0 / 0 |
| 设计模式质量核对 | 950+65+6,820+560+80 = 8,475 kg = 核心 wet_mass_kg |

---

## 3. 证据文件清单（`reports/ui_redesign/v2/`）

| 文件 | 内容 | 对应验收 |
|---|---|---|
| `01_design_mode.png` | 1600×1000 设计模式：零件栈 / 3D 演播棚 / 检查器（总览、分级、环境） | 7 |
| `02_design_part_selected.png` | 3D 点击拾取燃料箱：高亮、悬浮标签、质量卡、schema 分组 | 6, 7 |
| `03_prelaunch.png` | 飞行模式待发：3D 双环、遥测、数据组、事件流、StageDock | 3 |
| `04_ring_drag.png` | 拖橙环至 59.1°（相机/选中不变） | 3 |
| `05_liftoff.png` | Space#1 点火离地 1.3 m：尾焰+烟，120.8 kN，下一级第二级 | 4, 9 |
| `06_ascent.png` | 上升 33.7 m / 17.2 m/s：D 偏航中（目标 Az 8.3° El 78.0°，操纵条 yaw −1.00） | 4, 5, 9 |
| `07_stage1_parachute.png` | Space#2 关机+开伞：伞衣、分级完成、事件 | 4 |
| `08_engine_plume_altitude_strip.png` | 尾焰压比 4 联条带（海平面/设计/20 km/真空） | 9 |
| `09_settings_help.png` | 设置弹层：改键表、开关、半径滑条、配置文件路径 | 2, 10 |
| `09b_help.png` | 帮助弹层：键位表、鼠标/相机、双环、模式说明 | 2, 10 |
| `10_layout_1280x720.png` / `10b_layout_1280x720_flight.png` | 1280×720 窄屏设计/飞行 | 7 |
| `11_layout_1920x1080.png` / `11b_layout_1920x1080_flight.png` | 1920×1080 宽屏设计/飞行 | 7 |
| `legacy_first_flight.png` | 旧场景 `rocket_first_flight.json`：3 件上升，双环隐藏并说明「飞控未启用 / 等待核心 attitude_target」，分级「分级完成」 | 11 |
| `measurements.json` | 全部原始测量与 69 项 checks detail | 1–12 |
| `measurements.md` | 人读版测量记录（10 节） | 1–12 |
| `pytest_final.txt` | `pytest pcw_ui/tests -q` 输出（115 passed in 26.34s） | 11, 12 |
| `evidence_console.txt` | evidence 运行控制台汇总（69/69, all_pass True） | 12 |
| `CHECKLIST.md` | 本文件 | 12 |

---

## 4. 边界与未完成/受限项（如实）

1. **legacy 场景飞控缺失**：核心对 `scenarios/rocket_first_flight.json` 不提供 `attitude_target / actuators`，UI 隐藏双环、飞控分组显示「—」、分级显示「分级完成 / 该载具没有分级计划」；不做假环/假数值。
2. **大气模型明细缺失**：`craft_analysis.environment` 仅给出天体/表面重力/海平面压强/大气模型名，无声速、密度、温度剖面；面板「大气」行显示「—（核心未提供）」；马赫数按 340.3 m/s 换算并在标签注明「（340.3 m/s 换算）」（截图 03 可见）。
3. **`exit_pressure_pa` 刚点火瞬间为 0 的视觉兜底**：羽流模型用 `chamber_pressure_pa / area_ratio` 估算出口压（仅视觉，稳态后以核心值为准）；已写入设计文档 §11/§13 与测试。
4. **3D 后端单一**：`SceneView` 抽象已就位，当前仅实现 Qt Quick 3D（`render/qt_scene.py`）；`--frameless` 窗口不支持拖动。
5. **FPS 波动**：本机窗口平均 FPS 受桌面合成器与其他进程影响（59–100 之间波动，断言阈值 ≥30）；非渲染瓶颈结论性数据。
6. **未改动项**：`pcw_ui/headless_smoke.py` 与 `pcw_ui/tests/conftest.py` 作为 v1 兼容保留；核心/格式库/夹具/场景/`agent_docs` 未触碰。