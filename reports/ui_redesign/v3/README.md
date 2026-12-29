# PCWEngine UI v3 证据索引（reports/ui_redesign/v3）

全部数值均来自真实 Qt 应用（`pcw_ui` 启动器 / `pcw_ui.design` / `pcw_ui.flight` 控制器）+ 真实核心
`target/release/pcw-headless.exe` 的现场运行，无手填/假数据。采集脚本：

```
py -m pcw_ui.evidence_v3       --out reports/ui_redesign/v3   # design,flight,rings,mission,probe
py -m pcw_ui.evidence_v3_extra --out reports/ui_redesign/v3   # launcher,audit,gimbal5km,layers,stall,offscreen
```

证据使用的 settings/layout 与临时写入均在 `_state/` 下；启动器证据把 `APPDATA` 临时指向
`_state/launcher_appdata`，不触碰真实用户 `%APPDATA%` 配置。v2 证据原样保留未动。

## 1. 验收数字速查

| 验收项 | 最终实测结果 | 来源 |
|---|---|---|
| pytest | **140 passed, 1 warning in 19.95 s** | `pytest.log` |
| 飞行 `--smoke` | rc=0，`ok=true`、`frames=25`、`camera.mode=locked`、`craft_fixed=true`、`anchor_screen=[769.5,422.0]`、`engines[0].source=core_v3`、`exit=restExit=[0,-4.86447,0]`、`fps=90.72` | `smoke_flight.log` |
| 设计器 `--smoke` | rc=0，`ok=true`、`service_ready=true`、`parts=5`、`frames=76`、`wet=8475 dry=2075 prop=6400 dv=4001.86`、`fps=144.63` | `smoke_design.log` |
| 启动器 `--smoke` / `--exercise` | 启动器 rc=0 `ok=true`；设计器 `--exercise` rc=0，9 步全 ok | `smoke_launcher.log`、`exercise.log`、`design_exercise/design_exercise.json` |
| 600 帧质心锚点残差 | 首飞总帧 1576 / 运动帧 1418；连续 600 帧 `max=0.0 px, mean=0.0 px, std=0.0 px`；独立投影复核 181 次 `max=1.14e-13 px`；craft 渲染位置唯一值 `[[0,0,0]]` | `camera_anchor_trace.json`、`mission_report.json.anchor_trace` |
| 卡顿 + 油门阶跃锚点 | 508 帧、5 次主线程阻塞（最大帧间隔 0.157 s，中位 0.016 s）、4 次油门阶跃（0.25↔1.0）；`err max=0.0 px, mean=0.0, std=0.0`；`unique_anchor_positions=1`，锚点恒 `(768,422)` | `stall_step_anchor_trace.json` |
| 真实拖拽 + 折叠 + 持久化 | QTest 拖 `stage` (154,517)→(474,297) → 落盘 x=336,y=284；点击 `summary` 折叠按钮 → collapsed=true；重开同一布局文件状态复现 | `design_report.json.drag_collapse/persistence`、`02/03_*.png` |
| 直角 + QML 审计 | **13** 个 QML（含 `qml_launcher`），`radius_ok_count=37`，`radius_bad=[]`、`focus_grabbing=[]`、`infinite_loops=[]`、`canvas_immediate=[]` → ok；QML 动画静态扫描 0 命中；唯一 Timer = ToastStack 4200 ms | `flicker_probe.json.qml_audit`、`layer_ab_report.json` |
| 双环（真实 3D 竖环） | az 0→90、el 90→25 由真实鼠标拖动写回核心；`blue_normal` 随 az 从 `[1,0,0]`→`[0,0,1]`；蓝环 bbox 60.2×244.9 → 112.1×246.1 px（透视椭圆），侧视 31.4×249.7 px | `rings_gimbal_report.json`、`26–29_*.png` |
| 万向节接口对齐 | `pivot=[0,-3.41447,0]`（零件中心）、`exit=restExit=[0,-4.86447,0]`、摆管臂 `1.45 m`、可见钟形 `0.78 m`（出口唇 z=1.45）；`source=core_v3` | `rings_gimbal_report.json.engine_static`、`30_engine_nozzle_static.png` |
| 近地摆管 / 5 km 5–6° 摆管 | 近地 100% 推力 46° 误差工况峰值 `4.031°`；**5 km 工况**（4510.2 m 处下达 `setAttitudeTarget(90°,60°)`，峰值截图瞬间遥测 4756.2 m / 152.2 m/s / 124.7 kN）峰值 **`5.979°`**（`at_least_5deg=true`、≤8° 核心限幅）；pivot→exit 1.4476 m、尾焰起点距核心出口 `0.0 m`、`plume.rot==quat`；峰值≥5.5° 截图 `captured_at_peak=true` | `gimbal_5km_report.json`、`32_engine_gimbal_5km.png`、`31_engine_gimbal_plume.png` |
| 尾焰压比测试 | 6 个高度档（0→80 km）压比 0.64→10000；海平面 overexpanded（3.325 m、烟尘 0.538）→真空 underexpanded（16.32 m、烟尘 0）；4 项检查全 True | `plume_pressure_ratio.json`、`plume_altitude_strip.png` |
| 模型资产 | 18 件、authored 2（`probe_core.glb` 816 tri、`capsule_mk1.glb` 684 tri，bbox 误差 0.0 mm）；夹具 4 件 bbox 0.0 mm / 3 接口平面 Δz=0.000 mm / 覆盖 100%（engine 新喷管 tri=3660、bottom r=0.17001）；预览图册 `model_sheet.png` 1734×800、warnings=[]（按新喷管几何重生成） | `geometry_check.json`、`model_sheet.json` |
| 设计器真实编辑（主） | 选中 #2 两接口；新增 tank 5→6；`fill` 1.0→0.5：wet 15295→12095、prop 12800→9600、dv 5156.7→4489.2；Stage 3 级提交；撤销/重做；删除回 5；另存副本；JNO 编译 5 件后由 craft-serve 打开 | `design_report.json`、`04–10_*.png` |
| 设计器审计补充（craft-serve） | 左键拖动相机不变 / 右键环绕（yaw 32→67.5）；`crew_member` 对 stack 节点全部不兼容且点击被拦（rev 不变）；节点级添加 chain `0.top→1`、`0.bottom→2`、`2.bottom→3`；`move_part` #3→#1.bottom（rev 3→4）；删除确认默认不级联被核心 `has_children` 拒绝（parts 4 不变）→ 显式级联 4→2 → Undo 回 4；`fill=2.0` 被 schema max 拒绝、`0.635` 量化 `0.65`、`0.5` 成功；Stage ignite targets=`[3]`、deploy_parachute targets=`[1]`；`Ctrl+S` dirty true→false（rev 9），`Ctrl+T` 保存后 `Popen(-m pcw_ui.flight <saved>)` 且文件存在 | `designer_audit_report.json`、`60/60b/61/62/63/64_*.png` |
| 启动器主页 | 三卡片直角主页；隔离 APPDATA 下真实执行：`newDesign`（写单 capsule_mk1 种子+Earth pad 模板 + 设计器子进程 rc=0）、`openInDesigner`（rc=0）、`openInFlight`（rc=0）、`importJno`（pcwformats 编译后设计器 rc=0，文件存在），6 项检查全 True | `launcher_report.json`、`50/51_launcher_*.png` |
| 服务未就绪 | 缺失 headless 路径：`service_ready=false`，提示「未找到 pcw-headless（请先 cargo build --release -p pcw-headless）」，`addPart` 被阻断返回 False | `design_report.json.service_unavailable`、`10_*.png` |
| 首飞全链路 | 设计器另存 → 飞行器加载 → 待发 events=[] → Space 点火 → Space 2 级（`EngineIgnition` T+00:01.5；`EngineCutoff`/`ParachuteDeployed` T+00:19.7）→ max 868 m → 伞降 landed=true（wall 24.06 s @2×）→ T+00:49.8 `GroundContact` → `GroundImpact`（法向 36.67 m/s, crashed）→ `StructuralBreakup` → `ComponentSeparated`；截屏 `40–47` | `mission_report.json`、`first_flight_events.json`、`first_flight_frames.json` |
| 坠毁工况 | 重置后俯仰 8° 冲向地面：真实 `GroundContact/GroundImpact/StructuralBreakup/ComponentSeparated`，相位 `wreck` | `mission_report.json.crash_test`、`48/49_*.png` |
| 闪烁探针（主） | 静止待发 `mean_abs_diff=0.0`、选中零件 `0.0`；燃烧 `2.0919`（7.40% 采样变化，羽流动态），`burning_fps=64.17` | `flicker_probe.json`、`flicker_audit.md` |
| 逐层 A/B（补充） | 静止连续帧 `0.0`（时钟 61.4 Hz）；关 rings `0.134`、shadows `0.581`、highlight `0.074`、clip `0.168`、smoke `4.731`、plume `0.983`（mean_abs_diff /255；时钟 61–64 Hz）；`QSG_ANTIALIASING=0` 独立子进程 rc=0 frames=46 | `layer_ab_report.json`、`layer_ab/*_on/off.png` |
| 分辨率 | 1280×720 实窗两应用；1920×1080 请求被系统屏幕上限钳制为 1539×844；offscreen 子进程成功生成真 1920×1080 QML 抓图（`image_px=[1920,1080]`，`layout_px_ok=true`），但无 OpenGL 表面/无 CJK 字体 → 仅布局几何证据，`acceptance_pass=false`，3D 视觉证据全部来自真实可见窗 | `design_report.json.size_*`、`flight_static_report.json.size_*`、`offscreen_1080_report.json`、`11/12/24/25_*.png` |

## 2. 截图清单

启动器：
- `50_launcher_home.png` 启动器默认主页（1600×900 物理像素，1280×720 逻辑 @dpr1.25）
- `51_launcher_after_actions.png` 真实执行新建/打开设计器/打开飞行器/JNO 导入后的状态栏

设计器：
- `01_design_default.png` 默认布局（直角面板）；`02_design_dragged_collapsed.png` 真实拖拽+折叠；
  `03_design_persisted_reload.png` 重开布局复现
- `04_design_selected_nodes.png`、`05_design_after_add.png`、`06_design_property_edited.png`、
  `07_design_stage_edited.png`、`08_design_after_delete.png`
- `09_design_jno_import.png`、`10_design_service_unavailable.png`
- `11_design_1280x720.png`、`12_design_1920x1080.png`（实际 1539×844）、
  `12_design_1920x1080_offscreen.png`（真 1920×1080 QML 布局，3D 空白/字体方块，仅布局证据）
- `60_design_move_target_nodes.png`、`60b_design_after_move.png`、
  `61_design_incompatible_nodes.png`、`62_design_delete_prompt.png`、
  `63_design_stage_targets.png`、`64_design_right_drag_orbit.png`

飞行器：
- `20_flight_default_panels.png`、`21_flight_clean_viewport.png`
- `22_flight_settings_rebind.png`（FloatingPanel 化设置）、`23_flight_help.png`（FloatingPanel 化帮助）
- `24_flight_1280x720.png`、`25_flight_1920x1080.png`（实际 1539×844）、
  `25_flight_1920x1080_offscreen.png`（真 1920×1080 QML 布局，仅布局证据）
- `26_rings_az0_before.png` → `27_rings_az90_after.png` → `28_rings_blue_el25.png` →
  `29_rings_side_view.png`
- `30_engine_nozzle_static.png`、`31_engine_gimbal_plume.png`、`32_engine_gimbal_5km.png`
- `40_mission_liftoff.png` … `47_mission_final_state.png`（真实首飞 8 张）
- `48_flight_ground_impact.png`、`49_flight_impact_aftermath.png`
- `model_sheet.png`（18 件三视角图册，新喷管几何）、`plume_altitude_strip.png`

逐层 A/B 对照（`layer_ab/`）：`rings_standby_on/off.png`、`shadows_pad_on/off.png`、
`highlight_selected_on/off.png`、`clip_near_far_on/off.png`、`smoke_pad_on/off.png`、
`plume_burning_on/off.png`。

## 3. 数据与日志

- 测试/smoke：`pytest.log`、`smoke_flight.log`、`smoke_design.log`、`smoke_launcher.log`、
  `exercise.log`、`design_exercise/`
- 主证据：`evidence_summary.json`、`design_report.json`、`flight_static_report.json`、
  `rings_gimbal_report.json`、`mission_report.json`、`camera_anchor_trace.json`、
  `first_flight_events.json`、`first_flight_frames.json`、`flicker_probe.json`、`flicker_audit.md`
- 补充审计：`extra_summary.json`、`launcher_report.json`、`designer_audit_report.json`、
  `gimbal_5km_report.json`、`layer_ab_report.json`、`stall_step_anchor_trace.json`、
  `offscreen_1080_report.json`
- 资产/几何/羽流：`geometry_check.json`、`model_sheet.json`、`model_sheet.png`、
  `plume_pressure_ratio.json`、`plume_altitude_strip.png`
- `first_flight_craft.pcwcraft.json`：设计器真实另存、随后被首飞真实加载的载具包
- 设计文档：`docs/UI_DESIGN.md`（v3，含本轮审计补充）

## 4. 未完成项 / 局限 / 需核心配合

1. `craft-serve` 尚无 `catalog` op：设计器目录用一次性 `pcw-headless serve --script` 只读查询；
   请核心在 craft-serve 暴露目录查询或在 open/get_state 附带目录。
2. Stage 动作仅 `ignite_engines` / `shutdown_engines` / `deploy_parachute` 可执行
   （`jettison` 只校验不执行、无 `coast`）；UI 不提供不可执行动作。
3. 摆管：近地 46° 姿态误差工况核心饱和于 4.031°（核心控制限幅结果）；5 km 转向工况实测
   5.979°（核心报告最大 6.12°、限幅 8°），已补齐任务书 5–6° 证据。若需近地也达 5–6° 需核心
   调整 TVC 限幅/增益。
4. 首飞中降落伞已展开且核心 `landed=true`，但核心测得下降法向约 36.7 m/s、触地法向撞击
   36.67 m/s，导致 `GroundImpact → StructuralBreakup`；UI 如实显示残骸/无控制权限，不伪造软着陆。
   软着陆需核心调整伞衣阻力/着陆阈值或使用更大伞衣。
5. 1920×1080：物理屏幕 1536×864（dpr1.25）使可见窗口被系统钳制为约 1539×844；offscreen 子进程
   能产出真 1920×1080 QML 布局抓图，但无 OpenGL/CJK 字体，不能作为 3D 视觉截图证据。
   1920×1080 布局同时由无窗单测校验。
6. 抗锯齿（AA）不能在 `QQuickView` 进程内实时切换；已用独立子进程 `QSG_ANTIALIASING=0`
   真实运行验证并记录画面差异。
7. 本轮未 `git commit` / `git push`；核心 agent 的未提交改动（`crates/**`、`tools/pcwformats/**`、
   `fixtures/**`、`scenarios/**`、`agent_docs/**`、`reports/core/**` 等）保持原样未被触碰。
