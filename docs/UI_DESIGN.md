# PCWEngine 界面与交互设计规范 v3（UI Design Language & Architecture）

> 适用范围：`pcw_ui/**` 与 `docs/UI_DESIGN.md`。本规范对应任务书
> `agent_docs/04_ui_layer_v3.md`；与 v2 文档冲突处以 v3 实现与本文为准。
> 只读参考核心协议：`agent_docs/03_core_engine_v3.md` §3–§4。本文不修改核心/格式/夹具/场景。

## 1. v3 目标与 v2 → v3 变更

| 主题 | v2 | v3 |
|---|---|---|
| 应用结构 | 单进程双模式，共用 `ui/controller.py` 巨型控制器 | **彻底分离**：`pcw_ui.design` 与 `pcw_ui.flight` 两个独立入口、独立控制器、独立 QML 根（`qml_design/DesignRoot.qml` / `qml_flight/FlightRoot.qml`），旧 `ui/controller.py` 已删除 |
| 视觉语言 | 圆角玻璃面板、PillButton | **全直角极简**：`Theme.radius = 0`，无 PillButton/GlassPanel；通用 `FloatingPanel`（拖动/折叠/隐藏/吸附/缩放/置顶/布局持久化） |
| 飞行相机 | 跟随 + 动态俯仰、pan、focus_lift | **craft 固定渲染坐标**：飞行模式 `locked` 相机，无 pan/lift/shake；首飞 600 帧质心锚点误差 0.0 px（独立复核 ≤1.14e-13 px） |
| 姿态双环 | 蓝环 billboard 屏幕片 | **真实 3D 竖直圆环**：随橙环方位绕世界 Up 同步旋转，透视投影，无 billboard；真实鼠标拖拽写回核心 `attitude_target` |
| 喷管/尾焰 | 与机体同节点、整段喷管 | 拆分**固定安装节点 + 万向节节点**，优先消费核心 v3 `gimbal_pivot/nozzle_exit/thrust_dir/quat`，尾焰挂接万向节出口并随摆管偏转 |
| 模型资产 | 全部代码生成 | 参数化继续程序化；重点零件支持 **authored GLB + manifest.json + geometry_check**；新增 18 件三视角预览图册 |
| 输入 | 部分键位可改、重复触发风险 | `InputState`/`InputMap`/`UiSettings` v3：Space 只绑定 `next_stage`、忽略自动重复、失焦清键防卡键、浮窗不抢焦点、飞行/设计两套独立可改键表、冲突提示 |
| 设计器编辑 | 本地直接改 JSON | 只经核心 **`craft-serve`** 服务增删/移动/属性编辑/Stage 编辑/撤销重做/保存；服务未就绪明确禁用并说明原因；JNO 导入走 `tools.pcwformats` 编译后再由核心打开 |

## 2. 架构与可替换边界

```
pcw_ui/
  design/    __main__.py · controller.py (DesignController) · craft_client.py (CraftServeClient/fetch_catalog/run_pcwformats_import)
  flight/    __main__.py · controller.py (FlightController)
  engine/    client.py (JSONL 客户端) · driver.py (EngineDriver 线程/时间尺度/指令队列) · types.py · locate.py
  model/     package.py (只读 pcw.craft/1) · catalog.py · document.py · assembly.py
  render/    timeline.py (RenderClock/PoseTimeline) · camera.py (OrbitCamera free/locked) · attitude_gizmo.py ·
             gimbal.py · plume_model.py · primitives.py · qt_scene.py · scene_builder.py · picking.py · coordinates.py
  assets/    part_geometry.py · builders.py · factory.py · authored.py · author_models.py · preview_sheet.py ·
             geometry_check.py · models/{probe_core.glb,capsule_mk1.glb,manifest.json}
  qml/       Theme · SquareButton · FloatingPanel · ShapeNode · Scene3D · RingsOverlay · SettingsOverlay ·
             HelpOverlay · PanelMenu · ToastStack · qmldir（共享组件）
  qml_design/DesignRoot.qml        （设计器根，只消费 DesignController）
  qml_flight/FlightRoot.qml        （飞行器根，只消费 FlightController）
  launcher.py + qml_launcher/LauncherRoot.qml（`py -m pcw_ui` 默认主页：新建设计/打开原生载具/导入 JNO）
  ui/        input_map.py · layout_store.py（纯逻辑，无 Qt 控制器）
  tests/     140 项（含 test_v3_contracts.py 14 项 v3 契约 + test_v3_audit.py 5 项 v3 审计缺口回归）
  evidence_v3.py       主证据采集器（py -m pcw_ui.evidence_v3 --out reports/ui_redesign/v3）
  evidence_v3_extra.py 补充审计证据（launcher/audit/gimbal5km/layers/stall/offscreen）
```

- **只消费原生包与核心协议**：`pcw_ui/**/*.py` 中无 `xml.etree/ElementTree/minidom`；JNO XML 仅由
  `run_pcwformats_import()` 启动子进程调 `tools.pcwformats` 编译，再由 `craft-serve` 打开。UI 不
  计算物理/飞控/Stage 状态机：姿态目标、摆管、压力、分级、冲击事件全部来自核心
  `Derived`/`state`/`events`。
- **可替换 UI 层**：逻辑层（`engine/`、`model/`、`render/` 纯数学、`ui/` 布局与输入、`assets/`）
  不依赖 QML；控制器通过 Qt Property/Slot 暴露 DTO；渲染经 `RenderBridge`（`qt_scene.py`）的
  `load_scene/apply_frame/set_gizmo_json/set_markers/project_point/pick` 接口。替换为 Web/其他
  渲染器时只需重写 `qt_scene.py` + QML 根，不改控制器与核心协议。
- 静态分离由 `tests/test_v3_contracts.py::test_design_and_flight_are_independent_applications`
  与 `test_ui_smoke.py` 校验：design 不 import `engine.driver`，flight 不引用 `CraftServeClient`，
  两应用无 `ui/controller.py` 与 `qml/Main.qml`，各自 ≥4 个 FloatingPanel。

## 3. 视觉语言：直角极简与 FloatingPanel

- `qml/Theme.qml`：`readonly property int radius: 0`；深墨表面层级 `ink/inkElevated/inkSunken/
  inkFloat/backdrop`，1 px 描边 `line/lineStrong/lineBright/grid`，强调色 `accent #38B6FF`
  （飞行/选择）、`prop #FF9A3D`（推进/橙环）、`success/warning/danger/parachute`，字体
  `Microsoft YaHei UI` 与等宽数字 `Cascadia Mono`，4 px 间距栅格（sp1..sp6）。
- 按钮 `SquareButton.qml`：MouseArea 驱动（**不设 focusPolicy / activeFocusOnTab**），保证
  键盘焦点始终留在视口/快捷键系统；状态只有 hover/pressed/disabled/selected 四种平涂。
- **FloatingPanel**（`qml/FloatingPanel.qml`）：
  - 标题栏（`Theme.titleH=28`）：`dragArea` 拖动，松手时按 `snapPx=14` 吸附左/右/上边
    （`snapEdge`），`bringToFront` 置顶；折叠按钮 `–/+`，关闭按钮 `×`（再次从面板菜单恢复）。
  - 右侧/底边/右下角三个缩放手柄（`minW=200, minH=90`），拖拽/缩放后 `persist(true)` 立即落盘。
  - 布局经 `ui/layout_store.py` 的 `LayoutBridge::setPanel/bringToFront/save` 写入
    `%APPDATA%/PCWEngine/layout_<app>.json`（`{version:1, app, panels}` 原子写）；启动时
    `loadFromStore`，损坏/部分字段回退默认并钳制到窗口内；`resetRequested` 信号恢复默认。
  - 设计器面板：`parts / stage / inspector / summary`；飞行面板：`telemetry / data / stage /
    events`；设置（`SettingsOverlay.qml`）与帮助（`HelpOverlay.qml`）也改为**真正的 FloatingPanel**
    （`panelId="settings"/"help"`，可拖动/折叠/关闭，无全屏遮罩 MouseArea，不吞键、不阻挡视口），
    关闭按钮通过 `FloatingPanel.closed()` 通知控制器。飞行中 `Tab` 切换全部面板隐藏（干净视口），
    `PanelMenu` 可单独隐藏/恢复；启动器 `qml_launcher` 同样全直角 + 窗口内边距，无圆角。
- 启动器主页 `pcw_ui/launcher.py` + `qml_launcher/LauncherRoot.qml` 不 import 任一应用控制器，
  只以子进程 `python -m pcw_ui.<design|flight> <craft>` 启动独立入口；`newDesign()` 写入
  单 `capsule_mk1` 种子 + 默认原生包 Earth pad scenario 模板（仅包结构，分析仍由核心打开时
  完成），`importJno()` 调 `tools.pcwformats` 编译后再打开设计器，UI 不解析 XML。
- 逻辑层与核心契约零依赖 Qt：替换为 Web/其他渲染器时只需重写 `qt_scene.py` + QML 根。

- 默认布局：`layout_metrics`（飞行）与 `design_layout_metrics`（设计）按窗口与分辨率计算，
  1600×1000、1280×720、1920×1080 下四面板均在窗内且互不重叠（单测
  `test_v3_metrics_and_floating_panel_defaults_fit_viewport`）；飞行 `events` 面板 y 已修正避免
  与 `stage` 面板重叠。
- 真实交互证据（`design_report.json`）：QTest 在 QQuickWindow 上真实鼠标拖拽 `stage` 面板
  从 (154, 517) → (474, 297)，落盘 `x=336, y=284`；点击 `summary` 折叠按钮（QML 实际屏幕坐标
  (1500.1, 689.5)）→ `collapsed=true` 并落盘；关闭重开同一布局文件后 `stage` 位置与
  `summary` 折叠状态完全复现（`03_design_persisted_reload.png`）。

## 4. 渲染时钟、位姿时间线与 craft 固定相机

- `render/timeline.py`：`PoseTimeline` 存核心 20 Hz 位姿样本（`PoseSample(t, pos, quat, vel,
  ang_vel, tick)`），`RenderClock.advance(wall_dt, time_scale, paused)` 累积渲染时间，按时间
  在相邻样本间 **slerp/lerp** 插值并夹在最新样本；暂停/时间尺度/卡顿均只改变播放时钟，不修改
  核心时间。`FlightController.setTimeScale` 同步调用 `EngineDriver.set_time_scale`，
  `togglePause` 同步 `set_paused`（核心按尺度推进 tick）。
- `render/camera.py`：`OrbitCamera.configure(scene, w, h, margins, mode="free"|"locked", anchor=...)`。
  - **飞行 locked**：`locked_target` 固定为 craft 质心锚点；渲染层将整机平移到渲染坐标
    **固定点** `(0, anchor_y, 0)`（`rocket_render_pos_unique = [[0,0,0]]`），相机 look-at 该锚点，
    航向/俯仰仅由玩家轨道输入决定；`pan/set_focus_lift/set_shake` 在 locked 模式下全部忽略；
    `pitch` 钳制 `[0, 85]`，`resetView` 只恢复默认视角不改 anchor。
  - **设计 free**：orbit/pan/zoom/focus_part 可用，无锁定。
  - 裁剪面随距离自适应：`near=clamp(dist*0.01, 0.05, 0.6)`，`far=clamp(dist*40, 400, 6000)`。
- **首飞 600 帧锚点实测**（`camera_anchor_trace.json`、`mission_report.json.anchor_trace`）：
  - 总渲染帧 1576，运动帧 1418；取连续运动 600 帧：
    `max = 0.0 px, mean = 0.0 px, std = 0.0 px`（验收 ≤0.05 px）。
  - 额外以 `bridge._rocket` 渲染位置经相机投影与视口中心独立比对 181 次：
    `max = 1.14e-13 px`；`rocket_render_pos_unique = [[0.0, 0.0, 0.0]]` 证明 craft 为固定渲染
    坐标而非相机追踪。
  - 上升/加速/开伞阶段帧数据见 `first_flight_frames.json`；截屏
    `40_mission_liftoff.png` … `46_mission_landed_touchdown.png`。
- **卡顿 + 油门阶跃锚点实测**（`stall_step_anchor_trace.json`）：真实点火起飞后 508 帧内
  人为注入 5 次主线程阻塞（每 0.125–0.14 s，最大帧间隔 0.157 s，中位 0.016 s）并做 4 次
  油门阶跃（1.0→0.25→1.0 两次），同时 `start_anchor_trace()` 记录逐帧锚点误差：
  `max=0.0 px, mean=0.0 px, std=0.0 px`，`unique_anchor_positions=1`，锚点恒为 `(768,422)`，
  `cam_target` 恒为 `[0,0,0]`（火箭已升至 117.9 m 仍固定渲染坐标）。
- 设计器自由相机与飞行锁定相机输入边界：设计器左键只做选择（拖动不改相机），右键拖动环绕，
  中键平移，滚轮缩放；飞行 `locked` 相机只有右键拖动可改 yaw/pitch（左键留给双环拖拽与零件查看）。
  设计器实测（`designer_audit_report.json.mouse`）：左键拖动前后 yaw=32.0/pitch=10.5/position
  完全不变（`left_drag_changed_camera=false`），右键拖动后 yaw 32.0→67.5
  （`right_drag_changed_camera=true`）。飞行帮助面板鼠标说明同步为「右键拖动空白 = 环绕」。

## 5. 键位与输入系统（`ui/input_map.py`）

- `InputState`：集合式 `down/pressed/released` + `key_down` 去自动重复（重复事件计入
  `repeat_ignored` 不产生边沿动作）、`capture_active` 期间抑制飞行操作、`focus_lost` 清空全部
  按下状态（防卡键，`focus_lost_count` 计数）、忽略失焦后的陈旧 key-up。`consume_edges` 每帧
  取出本帧按下的动作。
- 飞行默认表 `FLIGHT_ACTION_TABLE`：`SPACE`→`next_stage`（**唯一动作**）、`SHIFT/CTRL`→节流
  增/减、`Z/X`→节流 100%/0%、`W/S/A/D/Q/E`→俯仰/偏航/滚转轴、`F`→相机复位、`TAB`→隐藏/显示
  浮窗、`P`→暂停、`R`→请求重置飞行、`H/?`→帮助、`ESC` 不可改。
- 设计器默认表 `DESIGN_ACTION_TABLE`：`CTRL+Z` 撤销、`CTRL+Y` / `CTRL+SHIFT+Z` 重做、
  `CTRL+S` 保存、`CTRL+T` 保存并试飞（启动独立飞行器子进程）、`F` 聚焦、`R` 复位视角、
  `DELETE` 删除选中（有子件先弹确认）、`TAB` 面板、`ESC` 不可改。
- 浮窗不抢焦点：`SquareButton`/`FloatingPanel` 不设 `focusPolicy/activeFocusOnTab`；设置改键
  捕获期间由 `InputState.capture_active` 抑制飞行动作，失焦清空已按下集合防卡键。
- 真实运行证据（`designer_audit_report.json.hotkeys`）：设计器 `Ctrl+S` 前 `dirty=true`（rev 9）
  → 后 `dirty=false`；`Ctrl+T` 真实调用 `save + Popen([python, "-m", "pcw_ui.flight",
  <saved copy>])`（证据中拦截 Popen 记录参数并验证目标文件存在），状态
  「已保存并启动试飞：audit_work.pcwcraft.json」，设计器保持运行；另由启动器/子进程
  `--smoke` 真实验证两应用可独立启动（`launcher_report.json`，全部子进程 rc=0）。
- `InputMap` 支持组合键 chord；`set_binding(action, tokens)` 返回 `(ok, conflict)`，冲突时提示
  `该按键已被「<动作>」占用`；`UiSettings`（`%APPDATA%/PCWEngine/ui_settings.json` 与
  `ui_settings_design.json`，version 3）持久化绑定与选项（`rings_visible`、
  `ring_radius_scale` 0.8–2.0）。
- 真实运行证据（`flight_static_report.json`）：设置面板把 `next_stage` 从 `Space` 改为 `N` 后
  生效，再绑同一键给 `throttle_up` 得到冲突提示「该按键已被「激活下一级」占用」，重置后恢复
  `Space`；`repeat_ignored=1`；`action_for_key("SPACE") == "next_stage"` 且仅该动作使用 SPACE。

## 6. 3D 姿态双环（`render/attitude_gizmo.py` + `qml/RingsOverlay.qml`）

- 目标方向由核心 `attitude_target` 的 `(azimuth_deg, elevation_deg)` 驱动（local ENU：
  `az=0` 为 −Z，向右为正；`heading_world(az,el) = (sin az·cos el, sin el, −cos az·cos el)`）。
- **橙环**：水平面内半径 `R` 的圆投影（azimuth）；**蓝环**：以当前航向为轴、位于竖直平面
  内的真实 3D 圆（真实世界点 `anchor + (cos el·h + sin el·Up)·R` 逐点透视投影），平面法线
  `blue_normal = normalize(cross(heading, Up))`。**禁止 billboard**：蓝环不是屏幕对齐圆，
  视线与航向共线时投影退化为竖直线段，侧视时呈竖直椭圆（`rings_gimbal_report.json`）。
- 绘制：`RingsOverlay.qml` 用 Canvas 消费 `bridge.gizmo` 的多段线数据（每帧由 Python 做世界→
  屏幕投影）；环体半亮、前弧全亮，手柄（橙/蓝菱形、箭头）点击命中优先于相机轨道拖动；
  `r_px < 6` 时自动隐藏避免小尺度糊点。
- 拖拽数学：橙环 —— 屏幕射线与过锚点水平面求交，`az = atan2(px, -pz)` 并按 `last_az` 解卷绕；
  蓝环 —— 射线与法线 `blue_normal` 的竖直平面求交，`el = atan2(z, s)`（`s<0` 处取 ±90°）。
  命中半径由 `ring_radius_for()` 钳制 `[3, 2×corner]`，默认 `RING_RADIUS_SCALE_DEFAULT=1.35`。
- 实测（`rings_gimbal_report.json`）：
  - 待发 `attitude_target=(0,90)`：gizmo az=0/el=90，`heading=[0,0,-1]`，
    `blue_normal=[1,0,0]`，蓝环 bbox 宽 60.2 px × 高 244.9 px；
  - 鼠标拖橙环手柄 `(881.6,434.8) → (769.5,297.2)`：核心回传 `az=90.0, el=90.0`，
    `heading=[1,0,0]`，`blue_normal=[0,0,1]`（随橙环方位同步旋转 90°），蓝环 bbox 宽 112.1 ×
    高 246.1 px（透视竖直椭圆）；
  - 再拖蓝环手柄 `(769.5,297.2) → (769.5,355.9)`：核心回传 `az=90.0, el=25.000000000000036`；
  - 轨道转到侧视角（`29_rings_side_view.png`）：蓝环 bbox 宽 31.4 × 高 249.7 px，仍为竖直椭圆。
  - 全程由真实鼠标按下/移动/松开事件驱动，经 `EngineDriver.set_attitude_target` 写回核心。

## 7. 发动机万向节、尾焰、伞衣与事件

- 分层（`render/gimbal.py` + `FlightController._compute_engine_visuals`）：
  - 固定安装节点：`part_shapes(def_id, layer="fixed")`（推力板 / 推力架 / 动力头 / 涡轮泵 /
    隔热裙 / 万向节安装座，占零件上半段 1.45 m，不随摆管旋转）；
  - 万向节节点：`part_shapes(def_id, layer="gimbal")`（万向节球 / 卡环 / 供应颈 / 燃烧室 /
    室帽 / **缩短钟形喷管 0.78 m** / 出口唇，枢轴在零件中心，下半段 1.45 m 随摆管偏转）；
  - **枢轴与出口对齐核心**：核心 `gimbal_pivot_local_m` 即零件中心（render-local
    `center=[0,-3.41447,0]`），`pivot_from_top_frac=0.5`（`pivotY=-0.5*sy+0.5*sy=0`）；
    核心 `nozzle_exit_local_m = pivot + R·(0,0,size.z/2)`，静止时 render-local
    `exit = restExit = [0,-4.86447,0]`，`pivot→exit` 摆管臂 1.45 m（= 半高），
    可见钟形 0.78 m 与出口唇 `z=1.45` 严丝合缝；旧版把 `restExit` 放到 `-1.96447`（零件顶）
    且默认 frac=0.534 的偏差已修正。姿态与位置优先取核心 v3 `Derived.engines[]` 的
    `gimbal_pivot_local_m`、`nozzle_exit_local_m`、`thrust_dir_body` 与 `gimbal_quat`，
    `source="core_v3"`。
  - 实测（`rings_gimbal_report.json.engine_static`）：`pivot=[0,-3.41447,0]`、
    `exit=[0,-4.86447,0]`、`restExit=[0,-4.86447,0]`（`restExit==exit` 差 0），
    `pivot_to_exit_arm_m=1.45`、`visible_bell_len_m=0.78`；静止对齐见
    `30_engine_nozzle_static.png`。
  - 近地摆管实测：上升段经蓝环把目标俯仰压到 40°（姿态误差 46.24°、100% 推力），核心回传
    `gimbalDeg=4.031`（该工况局部饱和），`exit=[0.10194,-4.86598,0]`，尾焰
    `pos=[0.10194,-4.86598,0]`、`shapes=21`（位置/朝向与万向节同步；`31_engine_gimbal_plume.png`）。
  - **5 km 工况 5–6° 实测**（`gimbal_5km_report.json`、`32_engine_gimbal_5km.png`）：真实点火
    满油门上升至 `4510.2 m`（150.0 m/s，wall 16.9 s @ time_scale=3，125 kN）时下达
    `setAttitudeTarget(90°, 60°)`（与双环同一条核心命令；峰值截图瞬间遥测高度 4756.2 m、
    152.2 m/s、124.7 kN）：TVC 核心摆管峰值
    **`gimbal_deg=5.979°`**（`at_least_5deg=true`、`within_core_limit_8deg=true`），
    pivot→exit 臂 `1.4476 m`（透视投影下 cos 分量），尾焰起点与核心出口距离 **`0.000000 m`**，
    `plume.rot == 引擎 quat`，`source=core_v3`。截图在 `gimbalDeg≥5.5°` 时抓取
    （`captured_at_peak=true`、`peak_gimbal_deg=5.979`）。
  - 核心报告 `reports/core/flight_control.md` 记载该 5 km 工况最大 6.12°、典型 5.6–6.03°；
    UI 真实运行峰值 5.979° 与其一致。
- 尾焰视觉模型（`render/plume_model.py::compute_plume`，只做视觉映射，压力来自核心
  `Derived`）：按出口压/环境压比 `pressure_ratio = p_exit / p_ambient` 决定 regime
  （<1 过膨胀收缩、≈1 设计、>1 欠膨胀扩张）、长度、半角、透明度、核心亮度、烟尘与激波钻石。
  实测表（`plume_pressure_ratio.json`，p_exit=65 kPa、throttle=1.0）：

  | 高度 m | 环境压 Pa | 压比 | 形态 | 长度 m | 半角 ° | 烟尘 |
  |---:|---:|---:|---|---:|---:|---:|
  | 0 | 101325 | 0.64 | overexpanded | 3.325 | 2.89 | 0.538 |
  | 6000 | 47200 | 1.38 | underexpanded | 4.624 | 8.24 | 0.0 |
  | 11000 | 22632 | 2.87 | underexpanded | 5.874 | 13.39 | 0.0 |
  | 30000 | 1172 | 55.46 | underexpanded | 10.907 | 34.11 | 0.0 |
  | 50000 | 79.8 | 814.5 | underexpanded | 15.474 | 52.92 | 0.0 |
  | 80000 | 0 | 10000 | underexpanded (vacuum) | 16.32 | 55.0 | 0.0 |

  四项检查（海平面过膨胀且比真空短、真空欠膨胀、烟尘随高度递减、长度随高度单调）均为 True。
  静态高度图：`reports/ui_redesign/v3/plume_altitude_strip.png`。
- 降落伞与事件：伞衣几何由核心 `ParachuteDeployed`/展开状态驱动（`_compute_canopy` 优先消费
  核心 `loaded=deployed && !grounded`，接地后泄气收拢），真实首飞截屏
  `44_mission_descent_canopy.png`、`45_mission_final_descent.png`；事件流
  `FlightController.EVENT_ZH/EVENT_TONE` 只翻译核心事件（StageActivated / EngineIgnition /
  Liftoff / EngineCutoff / ParachuteDeployed / StagePlanCompleted / GroundContact /
  GroundImpact / StructuralBreakup / ComponentSeparated 等），待发不伪造 T+0 冲击（实测
  `standby.events=[]`、`has_t0_impact=false`）。飞行数据面板修复 stage 行丢失、增加「控制权限」
  （残骸 `control_authority=false` → 无控制权限）、残骸/失能/倾角≥45° 警告，无推进剂时顶部
  包摘要显示「干重 · 无推进剂」。

## 8. 模型资产管线（接口严丝合缝 + authored GLB）

- **参数化零件**：`assets/builders.py` + `part_geometry.py` 按目录尺寸与接口节点程序化生成
  （cache 位于用户缓存目录，**不手改 cache**；`generate_assets.py` 重新生成）。
- **重点零件 authored GLB**：`pcw_ui/assets/models/{probe_core.glb,capsule_mk1.glb,manifest.json}`，
  由 `assets/author_models.py` 生成；`assets/authored.py::resolve(def_id, size)` 仅在 manifest
  的 def_id/包围盒尺寸匹配时优先返回 GLB 路径，尺寸或文件异常时回退程序化并记录 warning。
  `capsule_mk1` 已按目录尺寸重写（render extents `[2.5, 3.0, 2.5]`，与目录一致）。
- **geometry_check**：`assets/geometry_check.py` 对每件检查 bbox 误差（≤5 mm）、接口节点
  （top/bottom/mount 等）位置/法向、装饰件外凸（hoop ≤5 mm），并把 authored 报告（含 trimesh
  三角形数/包围盒）合并进 `check_document()` 总 PASS。实测
  `geometry_check.json`：`probe_core bbox_err_max=0.0mm tri=816 PASS`、
  `capsule_mk1 bbox_err_max=0.0mm tri=684 PASS`；夹具 4 件 `uid0 capsule_mk2 / uid1
  parachute_canister / uid2 fuel_tank_medium / uid3 engine_chem_m2`（新喷管布局 `tri=3660`，
  `bottom r=0.17001 m`）bbox 误差 0.0 mm、三段接口平面 Δz=0.000 mm / 覆盖率 100% 全 PASS；全部 18 件通过。
- **预览图册**：`assets/preview_sheet.py`（Pillow 软件光栅化，正交投影 + painter + 平面光照 +
  2× 超采样，每件 3 视角：3/4、侧视、顶视；目录来自核心 catalog，失败回退 `factory.CANONICAL`）。
  本轮按新喷管几何重新生成：`model_sheet.png` `parts=18, authored=2, warnings=[]`、
  `size=[1734,800]`；未手改任何 `assets/cache`。

## 9. 设计器：只经核心 `craft-serve` 的读优先数据驱动

- `design/craft_client.py`：`CraftServeClient` 启动 `pcw-headless craft-serve`（JSONL stdio），
  封装 `open/get_state/add_part/move_part/remove_part/set_property/set_stage_plan/undo/redo/
  save/save_as/close`；`CraftServeError.friendly()` 把核心错误码转为中文提示；`locate_headless`
  找不到可执行文件时 `start()=False` 且给出「未找到核心程序」类原因。catalog 读取：
  `fetch_catalog()` 经 `pcw-headless serve --script` 只读查询（核心 `craft-serve` 尚未暴露
  catalog op，见 §11）。
- `design/controller.py`（DesignController）：**无任何写盘/JSON 修改/物理计算代码**；所有编辑
  发往 `craft-serve` 并把返回的 revision / craft / analysis / validation 映射为 QML DTO：
  - 选中零件显示 `attachment_nodes`（可选接口，含位置/法向/半径/占用状态，点击插入点决定
    新零件挂载位置）；目录面板按类别过滤并显示接口摘要；
  - 属性表单由核心 `property_schema` 生成（可编辑数值/滑块、只读字段），提交走
    `set_property`，成功后弹出核心差值提示（WET_MASS / PROPELLANT / DELTA_V / TWR）；
  - Stage 面板基于核心 `stage_plan` 草稿式子集：增删级、改名、增删动作（`ignite_engines` /
    `shutdown_engines` / `deploy_parachute`）后 `set_stage_plan` 提交；
  - 撤销/重做/保存/另存为/试飞按钮均映射核心 op；服务未就绪时整块禁用并显示横幅原因
    （只读降级，不允许本地假编辑）。
- 真实实测（`design_report.json` + `design_exercise/design_exercise.json`）：
  - 选中 `#2 Fuel Tank M`：接口 2 个（top/bottom），截图 `04_design_selected_nodes.png`；
  - 新增 `fuel_tank_medium`：零件 5→6（uid=5），`05_design_after_add.png`；
  - 属性 `fill` 1.0→0.5：核心 rev 2，`wet 15295→12095 kg`、`prop 12800→9600 kg`、
    `dv 5156.7→4489.2 m/s`，状态栏含 `WET_MASS -3,200 kg / PROPELLANT -3,200 kg /
    DELTA_V -668 m/s / TWR +0.21`，`06_design_property_edited.png`；
  - Stage 草稿新增第 3 级「第三级（v3 证据）」+ `ignite_engines` 提交成功（3 级），
    `07_design_stage_edited.png`；撤销/重做零件数 6/6，删除新增零件后回到 5，
    `08_design_after_delete.png`；
  - 另存为 `first_flight_craft.pcwcraft.json`（`isFixture=false`），供飞行器真实首飞链路加载；
  - `--exercise` 9 步骤（save_as_copy / is_fixture_false / add_part / set_property_fill /
    remove_part / stage_draft_apply / undo / redo / save_final）全部 ok。
  - JNO 导入：`fixtures/jno/__new__.xml` 经 `tools.pcwformats compile` 生成 5 件包（4 warnings）
    后由 `craft-serve` 打开，状态栏提示「已导入 __new__.xml 并由核心打开」，
    `09_design_jno_import.png`。
  - 服务缺失降级：指定不存在的 headless 路径 → `service_ready=false`，提示「未找到
    pcw-headless（请先 cargo build --release -p pcw-headless）」，`addPart` 被阻断返回 False，
    `10_design_service_unavailable.png`。
- **v3 审计补充（设计器 `craft-serve` 真实编辑闭环补充证据，`designer_audit_report.json`）**：
  - **节点兼容预览**：目录 `interface_type/accepts` 判定兼容性；对 stack 节点选择
    `crew_member`（interior）时全部节点 `compatible=false`、`state=incompatible` 并给出原因
    「接口不兼容：crew_member 提供 interior，该节点只接受 stack」，点击被 UI 拦截且核心
    revision 不变（`61_design_incompatible_nodes.png`）。不兼容节点 3D/列表 marker 变暗灰不可点；
    pending move 时禁止目标为自身/子树。
  - **节点级添加**：capsule_mk1 上先自动挂 tank_a（uid1, parent0.top），再显式点选空闲
    `capsule.bottom` 挂 tank_b（uid2, parent0.bottom），再显式点选 `tank_b.bottom` 挂
    engine（uid3）；空 craft 才允许无 attach 创建根，非空无兼容节点时拒绝并 warning。
  - **`move_part`**：选中 engine `beginMoveSelected` → 点击 tank_a 展示目标节点
    （`60_design_move_target_nodes.png`）→ 点击空闲 `tank_a.bottom`；核心 `move_part` 成功
    后 UI 才退出移动模式并 adopt 核心状态：`parent 2→1, parent_node 'bottom'`，核心 rev
    3→4，状态「已移动 #3 → #1.bottom · 核心 rev 4 · 分析未变化」（`60b_design_after_move.png`）；
    根件移动被拒绝并提示 `cannot_move_root`；取消移动还原源件选择。
  - **删除确认（默认不级联）**：删除有 1 个子件的 tank_a 时不再 2 秒二次删除，而是返回 False
    并弹 `deletePrompt`（uid/childCount=1/message，`62_design_delete_prompt.png`）；
    「仅删本件(不级联)」`confirmDeleteNoCascade()` 调核心 `remove_part(cascade=false)` 被拒绝
    （`has_children`，rev 4 与部件数 4 不变）；「级联删子树」`confirmDeleteCascade()` 成功
    （parts 4→2）；Undo 后恢复 4 件；Esc 取消确认框。
  - **属性 schema 校验**：`fill=2.0` 超出 max=1 在 UI 拦截，提示「「填充比例」不能大于 1
    （按 schema max 限制输入）」，核心 rev 不变；`fill=0.635` 按 step=0.05 量化并夹紧为
    `0.65`（rev 7，核心差值提示 WET_MASS -2,240 kg 等）；`fill=0.5` 成功（rev 8，
    WET_MASS -960 kg）。枚举校验 options、文本截 120、布尔解析、整数步仍存 int。
  - **Stage 目标筛选**：`ignite_engines/shutdown_engines` 只列 engine、`deploy_parachute`
    只列 parachute；夹具上 ignite targets=`[3]`、deploy targets=`[1]`，不适用目标被
    `stageToggleActionPart` 拒绝（`63_design_stage_targets.png`）。
  - **设计器鼠标**：左键只 `pick` 不环绕（实测相机不变）；右键拖动环绕（yaw 32→67.5），
    中键平移，滚轮缩放（`64_design_right_drag_orbit.png`）。
- **启动器主页（`py -m pcw_ui`，`launcher_report.json`、`50/51_launcher_*.png`）**：
  三卡片直角主页（新建设计 / 打开原生载具选设计器或飞行器 / 导入 JNO XML）+ 状态栏；
  在隔离的临时 APPDATA 下真实串行执行并子进程跑 smoke：`newDesign` 写入单 capsule_mk1 种子
  + Earth pad scenario 模板并启动设计器子进程（rc=0）；打开夹具到设计器（rc=0）与飞行器
  （rc=0）；`importJno` 经 `tools.pcwformats` 编译 `fixtures/jno/__new__.xml` 后启动设计器
  （文件存在、rc=0）；6 项检查全 True。启动器不 import Design/FlightController，不建
  EngineDriver，不写物理/JSON 编辑。

## 10. 防闪烁策略

见 `reports/ui_redesign/v3/flicker_audit.md`（五层：共面高亮壳/标带 → 透明羽流烟雾排序 →
阴影贴图 → 裁剪面/AA → QML 定时刷新），核心规则：取消高亮壳改为材质着色、装饰环真实外凸
4 mm、unlit/透明材质 `NeverDepthDraw` 且不投影不受影、near/far 随距离自适应、RingsOverlay
协作式 Canvas 仅变化重绘、全 QML 无 `Animation.Infinite`/`Canvas.Immediate`/焦点抢占。
- `RenderBridge` 增加逐层 A/B 开关 `shadows/plume/smoke/highlight/rings/clip`（`setLayer/layerEnabled/
  layer_states`，环境变量 `PCW_LAYER_OFF` 亦可关闭），真实飞行应用逐层开关抓帧：静止连续帧
  `mean_abs_diff=0.0`；单独关闭 rings/shadows/highlight/clip/smoke/plume 均产生对应像素差
  （0.134 / 0.581 / 0.074 / 0.168 / 4.731 / 0.983），时钟实测 61–64 Hz；全 QML 动画静态扫描
  0 命中、唯一 Timer 是 Toast（4200 ms）。`QSG_ANTIALIASING=0` 只能通过独立子进程验证
  （rc=0，smoke frames=46；QQuickView 不能进程内切 AA），详见 `layer_ab_report.json`。

## 11. 已知边界、缺失字段与需核心配合

1. **`craft-serve` catalog op**：核心 `craft-serve` 当前未暴露读取零件目录的 op，UI 暂以一次性
   `pcw-headless serve --script` 只读查询替代；建议核心在 `craft-serve` 增加 `catalog` op
   或在 `open/get_state` 响应中附带目录，避免二次进程。
2. **Stage 动作子集**：核心 `validate_stage_plan` 当前支持 `ignite_engines` /
   `shutdown_engines` / `deploy_parachute`；`jettison` 仅校验不执行，UI 不提供；不支持
   `coast` 动作。
3. **万向节偏转上限与工况**：本机近地 100% 推力 + 46° 姿态误差工况下核心摆管饱和于
   **4.031°**；真实 5 km 上升段（4510 m, 150 m/s）转向 az 90°/el 60° 工况下核心实测
   **5.979°**（核心报告最大 6.12°、限幅 8°），满足任务书 5–6° 摆管证据要求。UI 已完整消费
   核心 `gimbal_quat/gimbal_deg`；近地工况角度较低是核心 TVC 限幅/控制增益结果，不是 UI 截断。
4. **触地结果**：真实首飞中降落伞成功展开（`ParachuteDeployed`），核心 `landed=true` 但下降
   法向速度约 36.7 m/s、触地法向撞击 36.5–36.7 m/s，事件流为 `GroundContact (T+00:49.8) →
   GroundImpact → StructuralBreakup → ComponentSeparated`；核心相位保留 `wreck` 语义，UI 如实
   显示（干重 · 无推进剂、控制权限「无控制权限（残骸）」、残骸/失能警告），不伪造软着陆。
   若期望软着陆，需要核心调整伞衣阻力/着陆判定或由设计器配置更大伞衣。
5. **1920×1080**：当前主机屏幕逻辑分辨率 1536×864（dpr 1.25），Qt 可见窗口被系统限制为
   最大约 1539×844（物理抓图 1924×1055），因此「窗口实拍」仍是 1539×844。已用
   `QT_QPA_PLATFORM=offscreen` 子进程以 1920×1080 真实生成两应用 QML 抓图
   （`12_design_1920x1080_offscreen.png`、`25_flight_1920x1080_offscreen.png`，
   `offscreen_1080_report.json`：`image_px=[1920,1080]`，两应用抓图内的面板布局坐标在窗内）；但 offscreen
   平台无 OpenGL 表面（Scene3D 视口空白）且无 CJK 字体映射（Glyph 为方块），故该抓图**只作
   1920×1080 QML 布局几何证据，不作 3D 视觉证据**（`acceptance_pass=false`，已如实记录），
   3D 视觉证据全部来自真实可见窗口；1920×1080 默认布局另外由单测
   `test_v3_metrics_and_floating_panel_defaults_fit_viewport` 在无窗条件下校验在窗内且不重叠。
   1280×720 实窗截图可用（`11_design_1280x720.png`、`24_flight_1280x720.png`）。
6. **发动机轴向长度（已对齐核心）**：核心 v3 的 `gimbal_pivot_local_m` 就是零件中心，核心
   `nozzle_exit_local_m = pivot + R·(0,0,size.z/2)`，故 pivot→exit 摆管臂 = 引擎半高
   **1.45 m**；UI 按任务书把**可见钟形喷管缩短为 0.78 m**（其余 0.67 m 为万向节组内的
   球/卡环/供应颈/燃烧室），并把枢轴精确放在零件中心、出口放在零件底面（核心
   `nozzle_exit_local_m`）。因此 `restExit==exit==[0,-4.86447,0]`、`pivot=[0,-3.41447,0]`、
   臂 1.45 m，与核心接口 0 偏差，同时可见钟形满足 0.7–0.9 m 要求。
7. **AA 运行时不可切**：`QQuickView` 不能进程内切换抗锯齿；已用独立子进程
   `QSG_ANTIALIASING=0` 真实验证应用可正常运行（`layer_ab_report.json.aa_off_subprocess`，
   rc=0, frames=46），并记录与默认画面差异，未声称做过进程内实时开关。
8. **设计器属性面板分组**：检查器使用核心 `property_schema` 的 `group/advanced` 字段生成
   「基础 / 结构 / 推进 / 气动（高级 · 默认折叠）」分组；属性值一律经 UI schema 预校验
   （有限值、min/max、step 量化、enum options）后再交核心 `set_property` 作为最终权威。
9. **核心联调（本轮已对齐）**：万向节枢轴/出口、Stage 目标、残骸/伞衣 HUD、5–6° 摆管等
   核心 v3 最终 exe 均已真实联调；剩余仅核心侧建议项（catalog op、更多可执行 Stage 动作、
   软着陆参数与 1920×1080 实际显示器）。UI 侧本轮顺带修复的联调缺陷：`FlightController`
   原先调用不存在的 `EngineDriver.send_command / reset_mission`，且 `togglePause/setTimeScale`
   未下发核心、重置后未把当前节流重新下发给新引擎进程；已改为 `queue_stage_activate /
   request_reset / set_time_scale / set_paused` 并在新 generation 重新 `set_throttle`，
   由 `test_flight_controller_uses_real_driver_entry_points` 回归覆盖。

## 12. 测试、命令与 v3 证据

- 测试：`py -m pytest pcw_ui/tests -q` → **140 passed, 1 warning in 19.95s**（`pytest.log`；
  旧 135 项 + `test_v3_audit.py` 5 项：设计器 CTRL+S/CTRL+T 默认键位、启动器独立主页与
  blank_craft_dict、设置/帮助 FloatingPanel、发动机万向节枢轴居中/钟形 0.78/出口吻合并对齐
  核心、飞行右键环绕与设计左键 pick 源码契约）。
- 两应用 + 启动器 smoke（真实核心，最终复跑）：
  - `py -m pcw_ui.flight --smoke` → rc=0，`ok=true`，`camera.mode=locked`、
    `craft_fixed=true`、`anchor_screen=[769.5,422.0]`、`engines[0].source=core_v3`、
    `exit/restExit=-4.86447`（`smoke_flight.log`）。
  - `py -m pcw_ui.design --smoke` → rc=0，`ok=true`、`service_ready=true`、`parts=5`、
    `analysis wet=8475 dry=2075 prop=6400 dv=4001.86`、`validation 0 errors/4 warnings`
    （`smoke_design.log`）。
  - `py -m pcw_ui --smoke` → rc=0，`ok=true`（`smoke_launcher.log`）。
  - `py -m pcw_ui.design --exercise reports/ui_redesign/v3/design_exercise` → rc=0，9 步全 ok
    （`exercise.log`、`design_exercise/design_exercise.json`）。
- 真实首飞链路（`mission_report.json`）：设计器另存 → 飞行器加载 `first_flight_craft.pcwcraft.json`
  → 待发 `events=[]` 无假冲击 → Space 点火（`EngineIgnition`）→ 上升 → Space 第 2 级
  （`EngineCutoff`/`ParachuteDeployed` T+00:19.7）→ max 868.0 m → 伞降 → `landed=true`
  （wall 24.06 s @ time_scale=2）→ 触地 T+00:49.8：真实事件 `GroundContact`、
  `GroundImpact`（法向 36.67 m/s，crashed）、`StructuralBreakup`、`ComponentSeparated`；
  总渲染 1576 帧，600 帧运动样本锚点误差 0.0 px；上升/加速/开伞截屏 `40..47`。重置后
  崩溃工况（俯仰 8° 冲向地面）同样产生真实 `GroundContact/GroundImpact/StructuralBreakup`
  （`48_flight_ground_impact.png`、`49_flight_impact_aftermath.png`）。
- 证据采集命令：
  - 主证据：`py -m pcw_ui.evidence_v3 --out reports/ui_redesign/v3`（阶段
    `design,flight,rings,mission,probe`，`evidence_summary.json` 全部 ok）。
  - 补充审计：`py -m pcw_ui.evidence_v3_extra --out reports/ui_redesign/v3`（阶段
    `launcher,audit,gimbal5km,layers,stall,offscreen`，`extra_summary.json` 全部采集 ok；
    offscreen 仅布局证据，`acceptance_pass=false`）。
  - 资产/几何：`py -m pcw_ui.assets.geometry_check --json reports/ui_redesign/v3/geometry_check.json`
    （PASS）；`py -m pcw_ui.assets.preview_sheet --out reports/ui_redesign/v3/model_sheet.png
    --json reports/ui_redesign/v3/model_sheet.json`；`py -m pcw_ui.plume_strip --out
    reports/ui_redesign/v3/plume_altitude_strip.png`。
- 证据索引与关键数字见 `reports/ui_redesign/v3/README.md`；截图覆盖设计器默认/拖拽折叠/
  持久化/选中节点/增删改/Stage/导入/服务降级/双分辨率，飞行器默认/干净视口/设置改键/帮助/
  双分辨率/双环四态/喷管静态与近地摆管/5 km 摆管峰值/首飞 8 张/崩溃 2 张，以及启动器 2 张、
  设计器审计 6 张（60/60b/61/62/63/64）、`layer_ab/*` 逐层 A/B、`model_sheet.png` 与
  `plume_altitude_strip.png`。