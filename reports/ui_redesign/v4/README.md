# PCWEngine UI v4 证据与验收报告

> 对应任务书 `agent_docs/06_ui_layer_v4.md`；设计规范见 `docs/UI_DESIGN.md`（v4）。
> 所有数字来自本轮真实运行；**Mock 核心与真实核心联调分开标注**，未伪造核心结果。
> 所有权边界：本轮只修改 `pcw_ui/**`、`docs/UI_DESIGN.md`、`reports/ui_redesign/v4/**`；
> 未修改 `crates/**`、`tools/pcwformats/**`、`fixtures/**`、`scenarios/**`、`agent_docs/**`、
> `reports/core/**`；未执行 git commit/push。

## 1. 交付摘要

- **单窗口**：`py -m pcw_ui` 走 `v4.shell.run_app`，只创建 1 个 `QQuickView`；主页/设计/飞行在
  `qml_v4/AppRoot.qml` 内页面栈切换；试飞不再启动第二个图形窗口；设置/帮助/确认全部窗口内浮层。
- **逻辑解耦**：`DesignPageController` 与 `FlightPageController` 独立，仅共享 `AppShell` 窗口壳；
  旧 v3 代码、QML 与测试保留。
- **设计页**：仅展示 `catalog` 返回的 `mvp_visible` 三件；3D 节点幽灵吸附、控制舱/储罐
  顶/底半径与高度手柄拖动、发动机参数面板（无自由造型手柄）、核心数据驱动属性/Stage/统计/HP、
  undo/redo/save/另存、服务未就绪禁用并提示；真实 `craft-serve` 适配层已打通。
- **飞行相机**：以当前瞬时质心为渲染原点（`position_frame_m` 场景平移 + `com_local_m` 插值），
  只允许右键环绕/滚轮缩放/F 或双击复位；600 帧质心锚点误差 `0.0 px`。
- **行星视图**：同一飞行页内切换；地球球体、载具标记、核心 `trajectory` 历史/预测线与高度/速度/
  apo/peri；轨迹未就绪明确提示，不自行计算轨道。
- **发动机/HP/事件/FX**：固定基座 + 摆动低模，按核心摆角/pivot/exit/dirs/engine_geometry 渲染，
  尾焰随摆向；HP 条、撞击尘/火花、爆炸火球/烟/碎片由核心事件驱动一次生成；UI 不自动关发动机/
  锁姿态/复位/切级。
- **输入与浮窗**：KSP/JNO 键位（W 低头、S 抬头、A/D 偏航、Q/E 滚转、Shift/Ctrl 油门、Z/X 满/零、
  Space 下一级）数值断言测试；修正 Qt 修饰键码 Shift/Ctrl 写反；浮窗可拖动/折叠/隐藏/吸附/
  布局持久化；全直角。

## 2. 真实运行命令与结果

### 2.1 全量 pytest

```powershell
Set-Location D:\PCWEngine
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
& D:\app\Python312\python.exe -m pytest pcw_ui/tests -q
```

结果（完整输出见 `pytest_v4.txt`）：

```text
163 passed, 1 warning in 28.51s
```

说明：包含全部 v3 基线测试（`test_ui_smoke.py`、`test_v3_audit.py`、`test_input_map.py` 等）与
新增 v4 测试 `test_v4_protocol.py`、`test_v4_frames_camera.py`、`test_v4_design_and_shell.py`。
警告为环境 `dash/testing/plugin.py` 的 pytest 弃用提示，与本任务无关。
运行完整 pytest 不要全局设置 `QT_QPA_PLATFORM=offscreen`（旧设计器 smoke 需真实显示渲染；
v4 offscreen smoke 在测试/子进程内单独设置）。

v4 新增测试覆盖重点：

- `test_v4_protocol.py`：mock 三件 catalog、新建/节点添加/几何/属性/移动/删除/撤销重做/回滚/警告/
  保存/重开；真实核心 `catalog/new/open/set_property` 与真实 `DesignPageController` 打开/新建/添加/
  属性/几何/另存。
- `test_v4_frames_camera.py`：az/el/四元数/ `scene_offset_from_frames`；发动机几何接口、尾焰压比；
  600 帧锁定质心相机锚点（含燃料消耗 COM 移动、阶跃/速度突变）；W/S/A/D/Q/E/Shift/Ctrl/Z/X/Space
  数值方向断言与自动重复/多键/失焦/文本编辑屏蔽/改键冲突/取消；双环/右键拖动/滚轮/中键不 pan；
  行星视图/轨迹不可用降级/保持飞船相机；地面撞击 HP/爆炸/无 UI 自动关机；真实核心遥测别名
  `mass_kg`+`resources`。
- `test_v4_design_and_shell.py`：catalog 三件、属性、Stage、undo/save、手柄拖动/边界/核心拒绝回滚、
  ghost 节点吸附、发动机无手柄、QML 静态 Ready + 直角检查、1360×800 浮窗默认布局不重叠与持久化、
  v4 单窗口 smoke 子进程。

### 2.2 单窗口 smoke

```powershell
$env:QT_QPA_PLATFORM='offscreen'
& D:\app\Python312\python.exe -m pcw_ui --mock --smoke --size 1440x900 `
  --smoke-out reports/ui_redesign/v4/smoke.json
Remove-Item Env:QT_QPA_PLATFORM
```

结果（`smoke.json`）：`ok=true`；步骤
`["home_loaded","design_loaded","flight_loaded","planet_view","home_return"]`；
每步 `visible_windows=1`、`visible_top_level_widgets=0`；`visible_window_counts=[1,1,1,1,1]`；
`single_top_level_window=true`；`design_parts=3`、`design_service_ready=true`、
`flight_service_ready=true`、`trajectory_ready=true`、`planet_mode="planet"`。

### 2.3 真实桌面窗口全链路证据

```powershell
& D:\app\Python312\python.exe -m pcw_ui.evidence_v4 --out reports/ui_redesign/v4
```

在真实可见桌面窗口（1360×800 逻辑，dpr=1.25，抓图 1700×1000）执行 13 张截图与测量；
同一命令内另外直连真实 `target/release/pcw-headless.exe` 采集 `real_core.json` 与真实
`FlightPageController` 状态。主要产物：

| 文件 | 内容 |
|---|---|
| `screenshots/01_home.png` … `13_flight_impact_explosion.png` | 13 张真实窗口截图（1700×1000，均 `ok=true`） |
| `measurements.json` | 窗口数量、设计/飞行/行星/撞击链路 DTO、相机 600 帧、FPS、摆管、真实 controller |
| `geometry_plume.json` | 发动机几何接口检查 + 尾焰压比测试（**mock core only**） |
| `real_core.json` | 真实 `craft-serve` 与 `EngineDriver` 直测（含 trajectory） |
| `design_saved_v4.pcwcraft.json` | 设计页保存的原生载具（设计→保存→飞行链路使用） |
| `smoke.json` | offscreen 单窗口 smoke 结果 |
| `pytest_v4.txt` | 全量 pytest 真实输出 |

## 3. 截图清单（全部真实抓图，1700×1000）

| # | 文件 | 内容 |
|---:|---|---|
| 1 | `screenshots/01_home.png` | 唯一主窗口主页（直角卡片：新建设计/打开原生载具/导入 JNO/最近/帮助/设置） |
| 2 | `screenshots/02_design_empty.png` | 设计页新建设计状态：仅 3 个 MVP 零件入口、控制舱根、四个 FloatingPanel |
| 3 | `screenshots/03_design_handles.png` | 设计页添加储罐+发动机后（半径不匹配允许）、选中储罐的顶/底半径与高度手柄 |
| 4 | `screenshots/04_design_engine_props.png` | 选中发动机：无自由造型手柄；属性面板含最大摆角/喷管长度，统计显示 Isp/TWR/Δv/质量/HP |
| 5 | `screenshots/05_design_help.png` | 设计页窗口内帮助浮层（快捷键/操作说明，非系统窗） |
| 6 | `screenshots/06_design_settings.png` | 设计页窗口内设置浮层（面板/布局/重置） |
| 7 | `screenshots/07_flight_idle.png` | 同窗口试飞飞行页待发：质心锁定近景、待发 HUD、HP/Stage/事件/遥测浮窗 |
| 8 | `screenshots/08_flight_burning.png` | Space 点火后上升：发动机燃烧中、高度/速度/压力比/推进剂消耗 |
| 9 | `screenshots/09_flight_gimbal_rings.png` | 5–6° 摆管与双环：核心 `gimbalPitch=6.0° / gimbalYaw=2.0°`（总 6.325°）、真实 3D 竖直蓝环+水平橙环、尾焰随摆向 |
| 10 | `screenshots/10_flight_settings_rebind.png` | 飞行页窗口内设置改键/冲突提示 |
| 11 | `screenshots/11_flight_help.png` | 飞行页窗口内帮助（KSP/JNO 键位与鼠标说明） |
| 12 | `screenshots/12_planet_view.png` | 行星视图：地球球体、载具标记、轨迹历史/预测、高度/速度/apo/peri 读数 |
| 13 | `screenshots/13_flight_impact_explosion.png` | 强制下降撞击→HP 损伤→储罐爆炸火球/烟/碎片/残骸事件流与 HP 归零 |

截图 07–13 飞行核心为 **Mock v4**（画面顶部 HUD 标注 `MOCK v4`），原因是真实核心
`fixtures/crafts/mvp_v4.pcwcraft.json` 海平面 TWR=0.73 无法离地（见 §6）；真实核心直测证据见 §5。

## 4. 关键实测数字（最近一次 `measurements.json` / `geometry_plume.json`）

### 4.1 单窗口

- 证据采集中各阶段窗口：`home/flight/flight_burning/planet/impact` 均为
  `visible_windows=1, visible_top_level_widgets=0`；`single_top_level_window_overall=true`。
- 无第二个 `QQuickView/QWidget/QMainWindow`；试飞由 `AppShell` 在当前 `QQuickView` 切页完成。

### 4.2 600 帧瞬时质心锁定相机（`measurements.json.anchor_camera`）

| 指标 | 实测值 |
|---|---:|
| frames | 600 |
| max_error_px | **0.0**（验收 ≤0.05） |
| mean_error_px | 0.0 |
| std_error_px | 0.0 |
| stall_step_px（第 180 帧注入 2500 m 高度阶跃 + 第 360 帧速度突变） | 0.0 |
| com_moved_range_m（燃料消耗导致的质心局部移动） | 0.030181 |
| position_moved_range_m（场景位置移动） | 2594.1326 |
| middle_mouse_pan_changed_camera | false |
| pass | **true** |

说明：`_update_scene_visuals(dt)` 内统一推进 `_com_alpha` 插值，使计时器、测试与证据循环都得到
时间一致的 COM；上方数字为修正后复测结果。相机 `camera.cur_target` 恒为渲染原点 `[0,0,0]`。

### 4.3 FPS（真实桌面窗口，`measurements.json.fps`）

最近一次：`window=[1360,800], rendered_frames=20, elapsed_s=1.531, fps=13.06, dpr=1.25`；
方法：`QQuickView.afterRendering` 计数在 1.5 s 墙钟内的增量（mock 飞行，真实桌面窗口）。
同一环境多次重复采集（含抓图与远程桌面合成调度）曾得到 8.96 / 13.57 / 33.96 / 41.58 的波动，
因此**仅如实报告最近值 13.06 与观测范围 8.96–41.58**，不作“稳定高帧率”声明。

### 4.4 发动机几何接口（`geometry_plume.json.geometry_interface_check`，Mock 核心值）

| 项目 | 数值 | 结果 |
|---|---|---|
| core pivot_local_m vs UI pivot_y | `[0,0.18,0]` vs `0.18` | `pivot_matches_core=true` |
| core exit_local_m / exit_radius_m vs UI | `[0,-0.6,0]` / `0.34` vs `0.34` | `exit_radius_matches_core=true` |
| base_shapes / gimbal_shapes | 5 / 5 | 固定基座与摆动下部分离 |
| gimbal bell | 底半径 0.34 m，高 0.78 m | `bell_uses_core_exit=true` |
| 材质双面 | `all_double_sided=true` | 透明/背面防闪烁 |
| 发动机自由造型手柄 | `engine_has_no_free_shape_handles=true` | 只允许参数面板 |
| 摆向 5°/2° | 核心 `exhaust_dir_local=[0.034899,-0.995588,-0.087103]`，UI 四元数旋转结果最大角误差 `0.0°` | PASS |

补充（当前运行的最新截图/遥测，来自 `measurements.json.chain.gimbal`）：修正 mock 手动摆管锁后
`09_flight_gimbal_rings.png` 对应 `derived.engines[0]={gimbalPitch:6.0, gimbalYaw:2.0, gimbal:6.325}`；
`ringsVisible=true`，`ringModel` 23 键，gizmo `visible=true, mode="3d", orangeOk=true, blueOk=true`。
真实核心 fixture 的 `engine_geometry` 字段值为 `pivot_local_m=[0,0.015,0]`、
`nozzle_exit_static_local_m=[0,-0.765,0]`、`nozzle_exit_radius_m=0.55`、`nozzle_length_m=0.78`；
UI 场景适配器直接读取核心返回的该结构（不在 UI 硬编码），`geometry_plume.json` 中的接口核对使用
Mock 核心值并已标注 `mock_core_only`。

### 4.5 尾焰压比驱动（`geometry_plume.json.plume_pressure_ratio_test`，Mock 核心）

| 工况 | 环境压 Pa | 出口压 Pa | Pe/Pa | 尾焰长度 m | 图元数 | regime |
|---|---:|---:|---:|---:|---:|---|
| 海平面 0 m | 101,251.1 | 261,591.7 | 2.5836 | 11.387 | 18 | underexpanded |
| 高空 30,000 m | 2,968.9 | 261,591.7 | 88.1106 | 23.387 | 18 | underexpanded |

`ratio_increases_with_altitude=true`；尾焰长度随出口/环境压比增大（11.387 → 23.387 m），
透明羽流不写深度、无硬灰锥，保留 v3 防闪烁策略。

### 4.6 设计→保存→同窗口试飞→行星→撞击链路（Mock 飞行核心，真实窗口）

- 设计：`service_ready=true`，catalog 三件；零件 `[[0,ctrl_uncrewed],[1,tank_steel_kerolox],
  [2,engine_kerolox_liquid]]`；核心统计行：干重 1,227.5 kg / 湿重 12,324.4 kg / 推进剂
  11,096.9/11,096.9 kg / 质心 `(0.000,-3.096,0.000)` m / 推力 186,433 N / Isp 299.27 s /
  TWR 1.54 / Δv 6,769.5 m/s；三级 HP 160/73/95。
- 储罐手柄：`top=1.0, bottom=1.0, height=3.5`；发动机 `handles=[]`，属性分组
  `['推进','基础']`，统计 TWR 1.543 / Δv 6,769.5 / Isp 299.27 / 湿重 12,324.376 kg。
- 保存：`design_saved_v4.pcwcraft.json`，2,157 bytes，`parts=3`，`dirty=false`。
- 飞行点火（`chain.flight_burning`）：高度 9.3 m、速度 8.3 m/s、发动机燃烧中、Pe/Pa 2.585；
  事件仅 `StageActivated`（已修复停靠期 0 m/s 伪 Landed/GroundImpact）。
- 摆管：`gimbalPitch=6.0° / gimbalYaw=2.0°`，尾焰/喷管随摆向，`ringModel` 23 键。
- 行星视图（`chain.planet`）：`view_mode=planet, trajectory_ready=true`；读数
  高度 80,022.1 m / 速度 31.1 m/s / 远地点 80,090.4 m / 近地点 0.0 m / 历史预测 2/79；
  `planetPayload.earthRadius=6371000.0`，含 `historyLines/predictedLines/launch/marker/apoText/periText`；
  `ui_computes_orbit=false`。
- 撞击（`chain.impact`）：`GroundImpact` 速度 40.94 m/s（3 接触点）、`GroundContact`、
  `PartDamaged`（含 HP 0/43.9/73/160 等）、`PartDestroyed`（#2/#1/#0）、
  `Explosion`（#1 钢制煤油/液氧储罐，参考半径 97.70 m，推进剂 9,545.0 kg）、`Landed`；
  HP 三件 `0.0/已损毁`；FX 计数 `dust=24, spark=29, fireball=8, smoke=10, debris=14`。
  `impact.engine_active=false` 是 mock 核心在储罐爆炸/发动机损毁后的权威状态，UI 未自行关闭
  发动机/锁姿态/复位/切级；`note` 已注明该工况由 mock 钩子强制下降触发。

## 5. 真实核心联调状态（`real_core.json` + `measurements.json.real_controller`）

真实 exe：`D:\PCWEngine\target\release\pcw-headless.exe`，`available=true`。

| 检查项 | 真实结果 |
|---|---|
| `craft-serve catalog` | `mvp_visible=[ctrl_uncrewed, engine_kerolox_liquid, tank_steel_kerolox]` |
| 打开 `fixtures/crafts/mvp_v4.pcwcraft.json` | `parts=3`；湿重 12,741.617 kg、干重 1,660.638 kg、推进剂 11,080.979 kg、推力 SL 91,281.771 N、Isp SL 150.615 s、TWR 0.73053、Δv_vac 6,184.603 m/s |
| `set_property nozzle_length_m` | 0.78 → 0.88，`changed=true`，`saved_exists=true` |
| `EngineDriver` 首帧 | `first_frame=true`，`frame_name="Earth"`，`position_frame_m=[6371003.32041319,0,0]`（地心 ECI），`com_local_m=[0,-3.159454,0]`，`altitude_m=3.3204` |
| 真实点火 | `engine_active=true`，`throttle=0.999447`，`thrust=91,215.635 N`（另一次采样 91,256.455 N），`ambient_pressure=101,285.426 Pa`，`launch_clamp=true` |
| 真实 `trajectory` 查询 | `ok=true, frame="eci", altitude=3.3204 m, speed=0, apoapsis=null, periapsis=null, history=5, predicted=2` |
| 真实 `FlightPageController` | `service_ready=true`、`service_status="真实核心飞行（v4 core）"`、`analysis_parts=3`、`core_com_contract=true`；遥测质量 `12,741.6 kg`、推进剂 `11,081.0 kg`；`stageActivate()` 后 `engineActive=true / 发动机燃烧中 / 油门 100%`；`trajectory_ready_after_refresh=true` |
| 真实 `DesignPageController` | `service_ready=true`；打开真实夹具摘要全部有值；真实新建→库选储罐→节点 marker 添加→`fill=0.5`→`set_geometry(1.1,1.3,2.6)`→`saveAs` 成功（新增单测覆盖） |

## 6. 未联调 / 降级项 / 需核心配合（如实汇报）

1. **真实夹具 TWR < 1 无法起飞**：`mvp_v4.pcwcraft.json` 海平面 TWR=0.73，真实核心点火后保持
   `launch_clamp=true`、高度 3.32 m，不能产生真实上升/摆管/下落/触地/爆炸事件链。故完整首飞视觉
   与撞击证据来自 **Mock 核心钩子**，截图均带 `MOCK v4` 标记；真实核心已验证到 `craft-serve` 全链路、
   首帧、点火推力/油门、trajectory 查询、真实 controller 双页连接。若需真实首飞截图/数值，请核心
   确认是否提供可离地的 v4 夹具或调整推力/质量/发射台夹持逻辑。
2. **真实坐标/轨迹契约差异**：真实 `position_frame_m` 是地心 ECI（约 6371 km），不是 UI 假设的本地
   场景坐标；真实 `trajectory` 返回 `frame="eci"` 且 `apoapsis_altitude_m/periapsis_altitude_m=null`。
   UI 已用 `launch_position` anchor 做纯显示 ENU 平移，不计算轨道；真实行星视图 apo/peri 只能显示
   0.0 占位。请核心确认冻结契约口径，或补齐本地场景位置/apo/peri 轨迹字段。
3. **真实 Derived/CraftAnalysis 字段别名**：真实派生质量为 `mass_kg`（非 `total_mass_kg`）、推进剂在
   `resources{kerolox:{amount,capacity}}`（非顶层 `propellant_mass_kg`）；真实分析为
   `twr_sea_level/total_thrust_sl_n/isp_sl_s/delta_v_vac_m_s/propellant_kg`（非 `twr/thrust_n/isp_s/
   delta_v_m_s/propellant_mass_kg`）。UI 已兼容两套并在真实 controller 单测验证；建议核心冻结文档
   统一命名或明确别名表，其他消费者也需知晓。
4. **真实 controller 点火后压力读数**：`telemetry_after_stage.pressureText` 采样显示 `Pe/Pa 0.000`
   （`gimbalText 0.00°`），可能为核心首帧 `exit_pressure_pa/ambient_pressure_pa` 尚未填充或采样早于
   新帧；UI 直接显示核心给值，未伪造。请核心确认首帧 engines 字段填充时序。
5. **FPS 波动**：最近快照 13.06 FPS（20 帧/1.531 s），同机重复采集 8.96–41.58；受远程桌面合成、
   抓图、调度影响，未做 GPU 级优化，不声称稳定帧率。
6. **1920×1080 实窗**：主机逻辑屏幕限制导致真实窗口截图为 1360×800（抓图 1700×1000）；1280×720/
   1920×1080 默认浮窗布局由单测几何断言覆盖，未伪造 1080p 实窗截图。
7. **模型资产管线降级**：按 v4 任务允许不做 authored GLB；v4 发动机/圆台全部为参数化 Qt 图元
   （#Cylinder/#Cone/#Box/#Sphere 等），v3 `assets/models`、`geometry_check`、`preview_sheet` 保留为
   遗留/可选，不在 v4 运行时依赖。
8. **Mock 核心**：`pcw_ui/v4/mock_core.py` 只用于单测/演示（环境压 8500 m 指数衰减、推进剂消耗、
   手动摆管锁、强制下降钩子等），所有 Mock 数字（摆管 6.0/2.0、压比 2.5836/88.1106、爆炸半径
   97.70 m 等）不是物理预测；真实核心数字以 §5 为准。

## 7. 旧 v3 成果回归

- v3 代码/证据目录全部保留：`pcw_ui/design/**`、`pcw_ui/flight/**`、`pcw_ui/assets/**`、
  `pcw_ui/qml_design|qml_flight|qml_launcher/**`、`reports/ui_redesign/v3/**`。
- 复用并回归：`FloatingPanel`（拖动/折叠/隐藏/吸附/布局持久化）、`input_map`（Space 唯一、多键、
  失焦清键、改键冲突；本轮修正 Shift/Ctrl 键码后旧测试仍通过）、真实 3D 竖直蓝环（不 billboard）、
  防闪烁材质/刷新策略、直角 QML 静态检查、v3 的旧 smoke/审计测试（包含在全量 163 passed 中）。
- v3 遗留入口 `py -m pcw_ui design|flight` 仍保留为兼容开发/测试命令，默认用户入口 `py -m pcw_ui`
  不会走多窗口流程。

## 8. 文件与设计文档索引

- 设计规范：`docs/UI_DESIGN.md`（v4，含架构、各页设计、输入、真实联调状态与限制）。
- v4 代码：`pcw_ui/v4/{shell,design_page,flight_page,craft_protocol,mock_core,scene_adapter,geometry}.py`；
  `pcw_ui/qml_v4/{AppRoot,HomePage,DesignPage,FlightPage,PlanetView}.qml`；
  `pcw_ui/render/frames.py`；`pcw_ui/ui/input_map.py`；`pcw_ui/__main__.py`。
- 测试：`pcw_ui/tests/test_v4_protocol.py`、`test_v4_frames_camera.py`、`test_v4_design_and_shell.py`。
- 证据采集：`pcw_ui/evidence_v4.py`（`python -m pcw_ui.evidence_v4 --out reports/ui_redesign/v4`）。
- v3 证据（保留）：`reports/ui_redesign/v3/README.md`、`flicker_audit.md` 等。