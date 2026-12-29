# PCWEngine UI v3 闪烁分层审计（flicker_audit）

本文件按任务书 §9 的五个层次记录**根因 → 修复 → 真实 A/B 证据**。所有数值来自
`reports/ui_redesign/v3/flicker_probe.json`、`layer_ab_report.json`、`camera_anchor_trace.json`、
`stall_step_anchor_trace.json` 与 `pcw_ui/qml/**` 静态扫描（`evidence_v3._audit_qml`）。
逐层 A/B 通过 `RenderBridge.setLayer(name, enabled)`（及环境变量 `PCW_LAYER_OFF`）在真实飞行
应用中开关单层并抓帧比较，开关状态由 `layer_states()` 和 `layer_ab_report.json` 记录。

## 1. 共面高亮壳 / 标带（z-fighting）

- **根因（v2）**：选中态在零件外表面叠半透明高亮壳；装饰 hoop 与筒体同半径共面，深度精度
  不足出现条纹闪烁。
- **修复**：
  - 取消高亮壳；选中/悬停由 `render/primitives.py::_apply_emphasis` 直接改写图元材质
    （提高基色亮度 + 少量 `emissiveFactor`，并保留原始基色 `c0` 供 A/B 关闭高亮时还原），
    场景始终只有一份几何。`ShapeNode.qml` 在 `layerHighlight===false` 时用 `shape.c0`。
  - 装饰环真实外凸 +4 mm（`part_geometry.py`），`geometry_check.py` 放行
    `decor_proud_mm <= 5` 且 bbox 容差 5 mm。
- **证据**：
  - `flicker_probe.json.idle_selected_part`：选中后连续 6 次抓帧（0.12 s 间隔）
    `mean_abs_diff_avg=0.0`、`changed_fraction_avg=0.0`（1924×1055、步长 8）。
  - 逐层 A/B `highlight_selected`：选中 Fuel Tank M 时 on/off 差异 `mean_abs_diff=0.074`
    （0.88% 采样点变化，仅高亮材质着色变化，无新增壳几何），对应
    `layer_ab/highlight_selected_on.png` / `_off.png`；关闭高亮后 viewport 恢复 c0 原色。
  - `geometry_check.json`：夹具 4 件 + authored 2 件 + 目录 18 件全部 PASS。

## 2. 透明羽流 / 烟雾排序

- **根因（v2）**：半透明羽流/烟雾网格写入深度和阴影，互相排序错误，视角变化/多喷管时整片闪烁。
- **修复**：
  - `ShapeNode.qml`：`u=1`（unlit 羽流核心/激波钻石/伞衣高光/烟雾）走独立 `glowSurface`
    （`NoLighting` + `SourceOver` + `NoCulling` + `Material.NeverDepthDraw`）且 `noShadow`；
    普通材质 `opacity<0.999` 切 `alphaMode: Blend` + `depthDrawMode: NeverDepthDraw`。
  - 烟雾透明度由 `bridge.smokeOpacity` 单点门控（`shape.sm==1`）；羽流形态由
    `render/plume_model.py` 按出口压/环境压比驱动，`smokeOpacity` 在渲染时钟更新而非 QML 定时器。
  - `layerSmoke` 绑定 `smokeRoot.visible` 与 smoke delegate `opacityScale`；`layerPlume` 绑定
    plume delegate `opacityScale`，可独立 A/B。
- **证据**：
  - `flicker_probe.json.idle_standby`：`0.0 / 0.0`（待发无羽流，画面完全静止）。
  - `flicker_probe.json.burning_plume`：连续抓帧 `mean_abs_diff_avg=2.0919`、
    `changed_fraction_avg=0.07399`、`burning_fps=64.17`（羽流自身连续形变，非整屏交替）。
  - 逐层 A/B `smoke_pad`（点火初 `smokeOpacity=0.412–0.466`）：关 smoke 后
    `mean_abs_diff=4.731`、`changed_fraction=0.133`（8 倍于 idle 噪声，说明烟层真实独立可见）；
    `plume_burning`：关 plume `mean_abs_diff=0.983`、`changed_fraction=0.0319`；两者关/开切换
    均无整屏黑白闪动（diff 集中在喷口下方局部区域）。

## 3. 阴影贴图

- **根因（v2）**：半透明/发光体投影把阴影贴图写脏，机体自阴影随视角乒乓。
- **修复**：
  - `ShapeNode.qml`：`noShadow = (shape.ns === 1 || unlit)`；`Model.castsShadows` 与
    `receivesShadows` 同时受控，发光羽流/烟雾/伞衣高光永不进入阴影贴图。
  - `Scene3D.qml` 两个投影主光 `castsShadow` 绑定 `bridge.layerShadows`；关闭 shadows 时不再
    生成/采样阴影贴图，可做 A/B。
- **证据**：
  - 逐层 A/B `shadows_pad`：待发台架场景关 shadows 后 `mean_abs_diff=0.581`、
    `changed_fraction=0.0521`（约 5.2% 像素为真实投影差异），开/关重复稳定；
  - 静止像素差 `flicker_probe.idle_standby = 0.0` 证明固定阴影贴图/参数无逐帧抖动；
  - 静态属性由 `test_v3_contracts.py` 与 `test_model_and_render_math.py` 覆盖。

## 4. 裁剪面 / 抗锯齿与深度精度

- **根因（v2）**：固定 near/far 在拉近/拉远时深度精度不足，地面与发射台共面产生摩尔纹。
- **修复**：
  - `render/camera.py`：`clip_near=clamp(dist*0.01,0.05,0.6)`、
    `clip_far=clamp(dist*40,400,6000)`（待发 0.2652 / 1060.87）。
  - `qt_scene._push_camera`：`layerClip` 关闭时固定 `near/far=0.5/900`（用于 A/B 隔离动态裁剪
    切换）；发射台/停机坪/网格用分段几何与细环，不共面覆盖。
- **证据**：
  - 逐层 A/B `clip_near_far`：当前距离 dynamic near/far 0.2652/1060.87 vs 固定 0.5/900，
    关掉动态裁剪后 `mean_abs_diff=0.168`、`changed_fraction=0.0176`（无地面条纹/闪白）；
    `layer_ab_report.json.pairs.clip_near_far` 记录 on/off 与两侧相机信息。
  - **AA**：`QQuickView` 不能进程内切换 AA；单独子进程 `QSG_ANTIALIASING=0` 运行
    `pcw_ui.flight --ui-smoke` 成功（rc=0、`ok=true`、frames=46、fps 约 108），与默认画面差异
    `mean_abs_diff=44.73`（含无 AA 边线变化与不同帧姿态；仅证明该开关可运行，不宣称已完成
    同帧 A/B）。真实默认 AA 截图见 `30_engine_nozzle_static.png`、`01_design_default.png`。

## 5. QML 定时刷新闪动

- **根因（v2）**：`Canvas.Immediate` 每帧重绘双环、`Animation.Infinite` 呼吸/高亮、按钮抢焦点。
- **修复**：
  - `RingsOverlay.qml` 默认协作式 Canvas（仅数据变化 `requestPaint`），root `visible` 绑定
    `bridge.layerRings`；无 `Canvas.Immediate`、无 `Animation.Infinite`。
  - 全部 13 个 QML（含 `qml_launcher/LauncherRoot.qml`）`radius` 为 `0` 或 `Theme.radius`；
    `SquareButton.qml` 仅 MouseArea，不设 `focusPolicy/activeFocusOnTab`；`FloatingPanel.qml`
    无 Behavior/PropertyAnimation/Transition，显示/拖动/折叠均为即时状态（含设置/帮助浮窗）。
  - 唯一周期 `Timer` 只用于 Toast 自动消失（`ToastStack.qml:59 interval 4200`）；
    渲染由 `RenderClock`（60 Hz）驱动，`FlightController._on_render_tick` 统一插值并推场景/HUD。
- **证据**：
  - `flicker_probe.json.qml_audit`：`qml_files=13`、`radius_ok_count=37`、`radius_bad=[]`、
    `focus_grabbing=[]`、`infinite_loops=[]`、`canvas_immediate=[]`、`ok=true`。
  - `layer_ab_report.json`：`qml_animation_hits=[]`（0 命中：Behavior/NumberAnimation/
    PropertyAnimation/Transition 等全部为空）；`qml_timer_hits=['qml/ToastStack.qml:59: interval: 4200']`；
    `floating_panel_animation_policy` 记录浮窗无动画。
  - 静止连续帧 `idle_consecutive.diff=0.0`（0.4 s 间隔，clock 61.4 Hz）；`flicker_probe`
    待发 `0.0`、选中 `0.0`。

## 逐层 A/B 实测汇总（真实飞行应用，`layer_ab_report.json`）

| 场景 | 关闭层 | mean_abs_diff（0–255） | changed_fraction | 时钟实测 Hz | 结论 |
|---|---|---:|---:|---:|---|
| 静止连续帧 | 无（不切换） | 0.0 | 0.0 | 61.4 | 无定时闪动 |
| rings_standby | rings | 0.134 | 0.0050 | 64.1 | 蓝/橙双环独立叠加，无残影 |
| shadows_pad | shadows | 0.581 | 0.0521 | 61.1 | 真实投影可隔离，无逐帧抖动 |
| highlight_selected | highlight | 0.074 | 0.0088 | 61.1 | 仅材质着色，无共面壳 |
| clip_near_far | clip | 0.168 | 0.0176 | 61.3 | 动态近远面可隔离，无摩尔纹闪白 |
| smoke_pad | smoke | 4.731 | 0.1330 | 61.3 | 烟层排序稳定、单点门控 |
| plume_burning | plume | 0.983 | 0.0319 | 61.3 | 羽流形变局部，非整屏闪动 |

## 诚实边界

- 早先 `flicker_probe` 中「静止 fps=0.0」是 `fps_current()` 依赖真实窗口 `frameSwapped` 时间戳，
  在待发无 swap 时未积累样本；A/B 报告另以 `frame_count` 0.35–0.4 s 墙钟差测渲染时钟频率
  （61–64 Hz），不将其冒充屏幕呈现 FPS。真实呈现 FPS 见燃烧段 `64.17` / smoke 日志
  `flight_smoke` 90.72、`design_smoke` 144.63（本机）。
- AA 无进程内开关，只做独立进程 `QSG_ANTIALIASING=0` 可运行性验证与画面差异记录。
- 燃烧状态下的像素变化来自羽流/烟雾局部动态与部分 HUD 数值刷新；逐层开关对照已将各层贡献
  分离到上表，不做额外夸大归因。
- 1920×1080 的 offscreen 抓图仅用于布局几何（见 `offscreen_1080_report.json` 的
  `acceptance_pass=false` 与 `limitation`），不用于 3D 闪烁/视觉结论。