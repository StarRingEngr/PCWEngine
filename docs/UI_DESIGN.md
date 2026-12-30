# PCWEngine 界面与交互设计规范 v4（单窗口 · 圆台三件拼装 · 质心锁定 · 行星视图）

> 适用范围：`pcw_ui/**`、`docs/UI_DESIGN.md`、`reports/ui_redesign/v4/**`。
> 本规范对应任务书 `agent_docs/06_ui_layer_v4.md`；只读冻结契约见
> `agent_docs/05_core_engine_v4.md` §2。v4 与 v3 或更早文档冲突时以 v4 实现和本文为准；
> v3 入口、测试、QML 与证据（`reports/ui_redesign/v3/**`）保留不删。本文不修改核心/格式/夹具/场景。

## 1. v4 目标与变化摘要

| 主题 | v3 | v4 |
|---|---|---|
| 窗口模型 | 独立设计器/飞行器进程 + 各自顶层窗口，主页另起子进程 | **单顶层窗口 + 页面栈**：`py -m pcw_ui` 只创建一个 `QQuickView`，主页/设计/飞行在 `qml_v4/AppRoot.qml` 内切换；试飞不再 `Popen` 第二个图形窗口 |
| 页面逻辑 | 两个应用分属不同进程 | 设计页与飞行页仍是两个**独立 controller**（`DesignPageController` / `FlightPageController`），只共享窗口壳 `AppShell`，切换时进入/离开分别创建、清理 |
| 设计零件库 | `serve --script` 取目录、全部旧件可见 | 仅消费 `craft-serve` 的 `catalog` op，只显示 `mvp_visible:true` 三件（`ctrl_uncrewed`、`tank_steel_kerolox`、`engine_kerolox_liquid`） |
| 设计拼装 | 节点列表 + 2D 表单式编辑 | 3D 圆台低模 + 节点幽灵吸附 + 控制舱/储罐顶/底半径与高度三手柄直接拖动 + 发动机数据驱动参数面板（无自由造型手柄） |
| 飞行相机 | craft 固定渲染坐标，锚点为机身参考点 | 锁定**当前瞬时质心**：`position_frame_m` 场景平移 + `com_local_m` 局部质心随燃料消耗插值；仍无 pan / focus_lift / 动态俯仰 / 地面推相机 / shake |
| 飞行视图 | 仅飞船近景 | 同一飞行页切 `飞船视图` ↔ `行星视图`：地球球体、载具标记、核心 `trajectory` 历史/预测线、高度/速度/apo/peri；UI 不计算轨道 |
| 发动机视觉 | v3 万向节/喷管层 | v4 参数化低模：**固定基座**（推力架/座/动力头）+ **可摆动下部**（燃烧室+钟形喷管），严格用核心 `gimbal_*` / `pivot` / `nozzle_exit_local_m` / `exhaust_dir_local` 与 `engine_geometry` |
| 战斗损毁反馈 | 旧事件翻译 | 核心事件直读：`PartDamaged` / `PartDestroyed` / `Explosion` / `GroundImpact` / `GroundContact` / `Landed`，含 HP 条、接触点尘/火花、一次性火球/烟/碎片；UI 不自动关发动机/锁姿态/切级/复位 |
| 输入 | v3 可改键，Space 唯一 | 保持 KSP/JNO 键位（W 低头、S 抬头、A/D 偏航、Q/E 滚转、Shift/Ctrl 油门、Z/X 满/零、Space 下一级）；修正 Qt 修饰键码 `SHIFT/CTRL` 写反；数值断言覆盖全部动作与方向 |
| 资产管线 | 参数化 + authored GLB 必需流程 | v4 **只做参数化低模**（Qt 内置图元，无 GLB 运行时依赖）；v3 `assets/models`、`assets/geometry_check` 作为遗留/可选保留 |

## 2. 目录与架构边界

```
pcw_ui/
  __main__.py              默认走 pcw_ui.v4.shell.run_app；保留 legacy design/flight 子命令与 run_launcher()
  v4/
    shell.py               AppShell / HomeController / run_app（单 QQuickView + 页面栈 + 进程内浮层）
    design_page.py         DesignPageController（只消费 craft-v4 协议；无写 JSON/物理/XML）
    flight_page.py         FlightPageController（mock 或真实 EngineDriver 同一路径；双视图/相机/输入/事件）
    craft_protocol.py      V4CraftServeClient（继承 v3 JSONL 传输，v4 catalog/new/add_part/set_geometry/set_property/open_path 适配）
    mock_core.py           MockCraftServeClient + MockFlightRuntime（测试/演示；不是物理引擎）
    scene_adapter.py       V4ScenePart / build_v4_scene / gimbal+engine_geometry 低模（纯 Qt 图元）
    geometry.py           v4 地球/程序化图元辅助（保留）
  qml_v4/
    AppRoot.qml            页面栈：home / design / flight，一个 QQuickView
    HomePage.qml           新建设计 / 打开原生载具 / 导入 JNO / 最近 / 设置 / 帮助
    DesignPage.qml         3D 视口 + 零件库/Stage/属性/统计浮窗 + 悬浮帮助/设置/确认条
    FlightPage.qml         飞船/行星视口 + HUD + HP/Stage/事件/遥测/飞行数据浮窗 + 设置/帮助/确认
    PlanetView.qml         地球球体、载具标记、历史/预测轨迹 Canvas（数据全由 controller 归一化后的 payload 提供）
  qml/                     v3 共享组件继续复用：Theme（radius 0）、FloatingPanel、ShapeNode、Scene3D 等
  render/frames.py         唯一坐标转换模块（新增 scene_offset_from_frames 地心→局部显示平移）
  ui/input_map.py          v3 InputMap/InputState 修正 SHIFT/CTRL Qt 键码
  tests/test_v4_*.py       v4 单测与回归（见 §10）
  evidence_v4.py           真实窗口证据采集器
```

- **只读消费**：`pcw_ui/**` 无 XML 解析；JNO 导入仍只经 `tools.pcwformats` CLI；设计编辑全部经
  `craft-serve`，飞行数据全部来自 `EngineFrame.derived` / `events` / `trajectory` 查询。
- **可替换边界**：逻辑/协议/场景适配层（`v4/craft_protocol.py`、`mock_core.py`、`scene_adapter.py` 图元
  描述、`render/frames.py`）不依赖 QML 具体页面；QML 页面只绑定 controller 的 Property/Slot。
  未来替换 Web/其他渲染器时，保留 `DesignPageController`/`FlightPageController` 的 DTO 与协议，
  重写 `qml_v4/*` 与图元桥即可；核心协议适配集中在 `craft_protocol.py` 与 `flight_page._init_real`。
- **真实核心契约适配点**（本轮联调定位并修复）：
  - 真实 `V4CraftServeClient` 继承 v3 `open()`，控制器原先调用 `open_path()` → 在 v4 适配器补
    `open_path(path) -> open(path)`；设计页真实打开/新建/添加/属性/几何/另存实测通过（§9）。
  - 真实 `CraftAnalysis` 字段名：`total_thrust_sl_n`、`isp_sl_s`、`twr_sea_level`、`delta_v_vac_m_s`、
    `propellant_kg`；Mock 曾用 `thrust_n/isp_s/twr/delta_v_m_s/propellant_mass_kg`。`_rebuild_summary()`
    现同时消费两套（真实字段优先），真实夹具摘要显示 `TWR 0.73 / 推力 91,282 N / Isp 150.61 s /
    Δv 6,184.6 m/s / 湿重 12,741.6 kg / 推进剂 11,081.0 kg`，不自行计算物理。
  - 真实 `Derived` 顶层质量为 `mass_kg`、推进剂在 `resources{kind:{amount,capacity}}`；旧 UI 只读
    `total_mass_kg/propellant_mass_kg` 会显示 0。现兼容 `mass_kg` 与 resources 求和（仅展示），
    真实 controller 遥测实测 `12,741.6 kg / 11,081.0 kg`。

## 3. 单顶层窗口与页面栈

- 入口：`py -m pcw_ui [craft路径] [--mock] [--smoke ...]` → `v4.shell.run_app`。
- `AppShell` 只创建一个 `QQuickView`，QML `AppRoot.qml` 用 `Loader`/页面容器切换 **home / design / flight**；
  设置、帮助、重命名/删除确认、错误提示均为窗口内 `FloatingPanel` 或直角 overlay，不调用系统弹窗。
- 页面生命周期：进入设计页创建 `DesignPageController`（启动/连接 `craft-serve` 或 mock）；
  试飞时设计页先保存当前原生载具到临时/用户路径，窗口内切到飞行页由新 `FlightPageController` 加载，
  旧设计 controller 关闭；飞行页返回设计页重新生成设计页 controller 并打开保存的载具。
- smoke：`py -m pcw_ui --mock --smoke --size 1440x900 --smoke-out reports/ui_redesign/v4/smoke.json`
  实测 `ok=true`，步骤 `home_loaded → design_loaded → flight_loaded → planet_view → home_return`，
  每步 `visible_windows=1`、`visible_top_level_widgets=0`；`single_top_level_window=true`，
  `visible_window_counts=[1,1,1,1,1]`，`design_parts=3`、`design_service_ready=true`、`trajectory_ready=true`。
- 真实桌面证据 `measurements.json.window`：`home/flight/flight_burning/planet/impact` 全部
  `visible_windows=1, visible_top_level_widgets=0`，`single_top_level_window_overall=true`。

## 4. 视觉语言与 FloatingPanel（复用 v3 直角体系）

- 全 UI 直角：QML 根与面板 `radius: 0`；颜色/间距沿用 `qml/Theme.qml` 深墨层级、青色 `#38B6FF`
  选择/飞行强调、推进橙 `#FF9A3D`、危险红；字体 `Microsoft YaHei UI` / `Cascadia Mono`。
- 共享 `FloatingPanel`：标题栏拖动、折叠（`–/+`）、隐藏（`×`，经浮窗菜单恢复）、置顶、边吸附、
  缩放、布局持久化到 `%APPDATA%/PCWEngine/layout_<app>.json`（`ui/layout_store.py`）。设置/帮助也是
  窗口内 FloatingPanel，不设抢焦点 Tab 焦点。
- 面板默认布局（适配真实 1360×800 逻辑视口，固定 y/h，QML fallback 同步）：
  - 设计页：左 `parts` y84..334、`stage` y344..790；右 `inspector` y84..464、`summary` y474..790；
  - 飞行页：左 `hp` y58..316、`stage` y326..522、`events` y532..790；右 `telemetry` y58..342、
    `data` y352..790。
  - 单测 `test_v4_design_and_shell.py` 验证 1360×800 下四面板在窗内、互不重叠、折叠/隐藏/拖动持久化；
    `test_v3_audit.py`/旧布局测试继续通过（旧 `FloatingPanel` 未破坏）。
- 飞行页顶部只保留：返回主页/设计、当前 craft 名、视图切换（飞船/行星）、暂停、倍速、复位、
  浮窗/浮窗菜单/设置/帮助；底部精简 HUD：T+时间、高度、速度、油门、级数、发动机状态（不循环动画）。

## 5. 设计页：三件圆台 3D 拼装

### 5.1 零件库、3D 与节点吸附

- `catalogModel` 只来自 `client.catalog()` 的 `mvp_visible` 三件；按钮为矩形列表项（无搜索树）。
  旧载具/JNO 导入仍通过打开路径加载，但不出现在新建设计零件库。
- 视口用 `scene_adapter.build_v4_scene()` 以核心返回的 `position_local_m`、`r_bottom_m`、`r_top_m`、
  `height_m` 生成圆台低模（8 段侧面 + 端盖，Qt `#Cylinder`/`#Cone`/`#Box` 图元），颜色取核心 `color`，
  半径不匹配自然形成台阶，不加装饰适配环。
- 添加：点击库项 `libraryClick(def)` → `ghostActive=true`；controller 依据当前零件 `attachment_nodes`
  生成屏幕节点 markers（`_markers`）；`endGhost(x,y)` 命中节点后调用核心 `add_part(def, attach_to,
  geometry)`；空载具才允许无 attach 放控制舱根；已有根无节点时状态栏提示先选连接节点（不本地伪造）。
- `move_part`（`startMoveSelected` + 目标节点点击）、`remove_part`（有子件弹窗口内确认条，可选级联）、
  `undo/redo`、`save/save_as` 全部转发核心并把返回的 craft/analysis/validation/revision 吸收为 UI 状态。
- 半径不匹配连接核心允许，UI 不阻止；`validation.warnings` 原样显示在摘要/状态，不阻断保存/试飞。

### 5.2 圆台手柄与属性

- 选中 controller/tank 时 `handles` 返回三项：`top`（r_top）、`bottom`（r_bottom）、`height`；3D 中绘制
  对应手柄菱形/圆环（`handle_rings` 由场景投影得到）。鼠标拖动时 `_apply_handle_drag` 计算手柄跟手
  的新值（径向向外增大半径、向上增高），拖动过程可本地预览；节流/松手调用核心 `set_geometry`，
  成功以核心返回重建几何/统计/位置并清预览；越界钳制到目录 `shape` 的 r_max/h_max；核心拒绝时回滚
  并 toast。
- 选中发动机：`handles=[]`，`selectedIsEngine=true`；只显示由核心 `property_schema` 数据驱动的分组
  属性面板（`group`/`advanced`，常用展开、高级折叠），可编辑项至少含 `max_gimbal_deg`、
  `nozzle_length_m`、`fill`；提交调 `set_property`；只读项灰显。
- 统计面板 `_rebuild_summary()` 只展示核心 `analysis` 字段：干重/湿重/总重/推进剂质量与容量/质心/
  推力/Isp/TWR/Δv/各级分析/每件 HP；`errors/warnings` 列表显示核心校验。
- 真实设计 controller 冒烟（本轮手动 + 单测）：真实 `craft-serve` 打开 `fixtures/crafts/mvp_v4.pcwcraft.json`
  `serviceReady=true`、摘要全部来自真实分析；新建 → 库选储罐 → 节点 marker 添加 → `fill=0.5`
  → `set_geometry(1.1,1.3,2.6)` → `saveAs` 成功（临时文件已落盘、`dirty=false`）。

## 6. 飞行页：瞬时质心锁定相机、双视图、行星

### 6.1 相机与渲染坐标（唯一坐标转换 `render/frames.py`）

- craft-local 右手系：+X 右/东、+Y 上（鼻锥）、+Z 后/南；`dir_from_az_el` 与四元数工具集中在
  `render/frames.py`；v4 新增 `scene_offset_from_frames(position, launch_position)`：本地帧直接取负，
  地心帧（真实核心 `position_frame_m≈[6371003.32,0,0]`）以前置 launch anchor 做局部 ENU 平移，
  仅用于显示，不做轨道/物理计算。
- 渲染原点 = 当前瞬时质心：箭体根节点固定原点，姿态用核心 `attitude`；每帧用
  `scene_offset_from_frames(position_frame_m)` 平移环境（地面/发射台/粒子）；零件按
  `position_local_m - com_local_m` 摆放；`com_local_m` 沿 RenderClock 在 `_update_scene_visuals(dt)`
  内插值（`_com_alpha += dt*60`，`_com_render = lerp(prev, cur)`）；相机目标恒为渲染原点，不读世界位置。
- 相机只响应显式用户输入：右键拖动（yaw/pitch 环绕）、滚轮缩放、`F`/双击复位；中键 pan 在锁定模式
  不改变相机（单测/证据 `middle_mouse_pan_changed_camera=false`）；无 `focus_lift`、动态俯仰、地面推
  相机、shake。设计页仍自由轨道/平移/缩放/聚焦，不影响飞行相机。
- **600 帧锚点实测（`measurements.json.anchor_camera`）**：`frames=600`，`max_error_px=0.0`，
  `mean_error_px=0.0`，`std_error_px=0.0`，`stall_step_px=0.0`，`com_moved_range_m=0.030181 m`（燃料消耗），
  `position_moved_range_m=2594.1326 m`，`pass=true`；第 180 帧注入 2500 m 高度阶跃、第 360 帧注入
  速度突变（80,-20,15 m/s）仍为 0 px。含燃料消耗质心移动工况已由新增单测断言
  `com_moved_range_m > 0.001`。
- **FPS 实测条件与结果**：`QQuickView.afterRendering` 计数在 1360×800 真实桌面窗口（dpr=1.25，
  抓图 1700×1000）1.5 s 墙钟测得；最近一次 `measurements.json.fps` 为
  `rendered_frames=20, elapsed_s=1.531, fps=13.06`。同一环境重复采集曾出现 8.96–41.58 的较大波动
  （受远程桌面合成/抓图调度影响），报告如实保留最近值与范围，不作“稳定 60 FPS”声明。

### 6.2 飞船视图 HUD 与状态

- HUD 最小固定读数：高度/速度/垂直速度/倾角/油门/质量/推进剂/时间/姿态目标/摆管角/出口环境压比/
  质心与位置（原始核心值）。`FlightPageController._update_telemetry()` 只读核心 derived，
  兼容 mock `total_mass_kg`/`propellant_mass_kg` 与真实 `mass_kg`/`resources[*].amount`；
  缺失显示 `—` 不伪造。
- 双环沿用 v3 已验证的真实 3D 蓝环（绕世界 Up 随橙环方位旋转，不 billboard）+ 水平橙环，由
  `attitude_gizmo` 投影到 Canvas；鼠标左键拖橙/蓝环写核心 `attitude_target`。本轮修复
  `_rebuild_gizmo` 把 tuple 直接 `round()` 抛 `TypeError` 的 bug（改为 flatten 后比较签名），
  实测 `ringsVisible=true`，`ringModel` 含 23 键（`orange/blue/blueBack/blueNormal/oh/bh/arrow/...`），
  gizmo `visible=true` / `mode='3d'` / `orangeOk=true` / `blueOk=true`。
- 发动机视觉（`scene_adapter.build_part_render` + `V4SceneView.set_v4_rocket_pose`/engine visuals）：
  - 固定基座：`base_shapes` 5 件，不随摆管旋转；
  - 摆动下部：`gimbal_shapes` 5 件（含钟形喷管，`height=0.78 m`、底半径取核心 `exit_radius_m`），
    按核心 `gimbal_pitch_deg/gimbal_yaw_deg` 四元数绕 `gimbal_pivot_local_m` 旋转；
  - 出口取核心 `nozzle_exit_local_m`（不自行从喷管长度反推）；喷焰起点对齐核心出口，方向变换自核心
    `exhaust_dir_local`；全部图元双面材质（`all_double_sided=true`）。
  - 几何接口证据 `geometry_plume.json.geometry_interface_check`（对 Mock 核心给出的 engine_geometry）：
    `core_pivot_local_m=[0,0.18,0] == ui_pivot_y=0.18`（`pivot_matches_core=true`），
    `core_exit_local_m=[0,-0.6,0]`，`exit_radius_matches_core=true (0.34)`，摆管 5°/2° 时核心
    `exhaust_dir_local` 与 UI 四元数旋转结果 `max_angular_error_deg=0.0`。真实核心 fixture 的
    `engine_geometry` 为 `pivot=[0,0.015,0] / exit_radius=0.55 / length=0.78`，场景渲染直接读取该结构，
    不在 UI 硬编码尺寸（报告中 mock 几何检查数值已标注 `mock_core_only` 来源）。
  - 摆管截图证据：本轮证据脚本修正 `gimbal_locked`（手动 `mockSetGimbal` 后不被自然控制覆盖），
    `09_flight_gimbal_rings.png` 对应 `derived.engines[0].gimbalPitch=6.0° / gimbalYaw=2.0° / 总 6.325°`，
    遥测同时显示摆管角 6.33°、Pe/Pa 2.593、推力 186,433 N。

### 6.3 行星视图与 `trajectory`

- 同一 `FlightPageController` 的 `setViewMode("planet"|"ship")`；切行星时发
  `{"query":"trajectory","entity":1,"history_seconds":600}`；切回飞船恢复锁定质心相机（状态不丢失）。
- `PlanetView.qml` 消费 controller 的 `planetPayload`：地球球体半径按 `earth_radius_m`（mock 实测
  `earthRadius=6371000.0`），载具标记由核心 `position_eci_m` 归一化，历史/预测轨迹线分别取
  `history`/`predicted` 的归一化 ECI 点；高度/速度/apo/peri 直接取核心字段；预测为空时只画历史并提示。
  相机在行星视图独立环绕/缩放，不锁定飞行器。
- 若查询未就绪/失败：`trajectory_ready=false`，显示明确“轨迹服务未就绪”提示，不自行计算轨道。
- 真实证据：`real_core.json.flight_serve.trajectory` `ok=true, frame="eci", altitude=3.3204 m,
  speed=0, apo/peri=null, history_points=5, predicted_points=2`；真实 `FlightPageController`
  `trajectory_ready_after_refresh=true`，行显示 高度 3.3 m / 速度 0.0 m/s / 远地点 0.0 m /
  近地点 0.0 m / 历史预测 5/2。注意真实核心返回 ECI 地与 apo/peri 为 null，UI 不补算；
  见 §11 需核心确认项。
- Mock 链路证据（`measurements.json.chain.planet`）：`view_mode=planet`、`trajectory_ready=true`、
  行 `高度 80,022.1 m / 速度 31.1 m/s / 远地点 80,090.4 m / 近地点 0.0 m / 历史预测 2/79`；
  `planetPayload` 含 `earthRadius/historyLines/predictedLines/launch/marker/apoText/periText`，
  `ui_computes_orbit=false`。

### 6.4 HP、事件、碰撞与爆炸反馈

- HP：`hpModel` 由核心 `Derived.parts[]` 生成（uid/name/hp/maxHp/状态）；mock 三件初始
  160/73/95，真实夹具核心返回 600/900/700，UI 原样显示；场景零件随 HP 变色（仅视觉）。
- 事件流：`eventsModel` 逐条消费核心事件并翻译中文；不生成不存在的 T0 冲击。mock 修复了停靠时
  `on_pad_hold` 仍触发 0 m/s `Landed/GroundImpact` 的伪事件（点火前仅保留真实 `StageActivated`）。
- 撞击链路（mock 钩子强制下降，非物理演示）：`GroundImpact` 速度 40.94 m/s（3 接触点）、
  `PartDamaged`（HP 0/43.9/73/160 等）、`PartDestroyed`（#2/#1/#0）、`Explosion`（#1 钢制储罐，
  参考半径 97.70 m，推进剂 9,545.0 kg）、`GroundContact`、`Landed`；HP 三件均 `0.0/已损毁`；
  粒子 FX 计数 `dust=24, spark=29, fireball=8, smoke=10, debris=14`，由事件 `position_local_m` 与
  `radius_m` 生成，一次性生命周期不循环。
- 无自动干预：UI 不在 `crashed/Landed/GroundImpact` 后关发动机、锁姿态、复位或切级；触发撞击
  前后 `engineActive` 与核心 `Derived.engines[0].active` 保持一致（单测
  `test_ground_impact_hp_explosion_events_and_no_ui_auto_shutdown`）。Mock 撞击时 `engine_active=false`
  是 mock 核心因储罐爆炸/发动机损毁自行关断的结果，UI 只反映。

## 7. 输入系统（`ui/input_map.py` + 两页 controller）

- 默认键位（KSP/JNO）：`W` 低头（el 减小）、`S` 抬头（el 增大）、`A` 左偏航（az 减小）、
  `D` 右偏航（az 增大）、`Q` 左滚转、`E` 右滚转、`Shift` 油门增、`Ctrl` 油门减、`Z` 满油门、
  `X` 零油门、`Space` 下一级（唯一动作）、`F`/双击复位视角、`P` 暂停、`R` 重置（需确认）、
  `Tab` 浮窗、`H/?` 帮助、`Esc` 不可改；设计页 `Ctrl+Z` 撤销、`Ctrl+Y`/`Ctrl+Shift+Z` 重做、
  `Ctrl+S` 保存、`Ctrl+T` 试飞、`F` 聚焦、`Delete` 删除（有子件确认）、`Tab` 浮窗。
- 行为规则：`InputState` 集合式按下 + 边沿；忽略 `auto_repeat`；多键同时按独立生效；输入框编辑
  时 `inputEditing=true` 屏蔽飞行键；失焦/切页清空按下集合防卡键；`Space` 仅在飞行输入模式且非文本
  编辑时触发一次 `_stage_activate`，不被 QML 按钮二次消费。
- 改键：设置浮窗（FloatingPanel）捕获新键，`InputMap.set_binding` 检查冲突并显示中文冲突提示，
  可恢复默认；飞行设置持久化在用户配置目录。本轮修正 `SHIFT/CTRL` Qt 键码写反（原 0x01000020 是
  Shift、0x01000021 是 Ctrl），旧 `test_input_map.py` 仍通过。
- 数值断言（`test_v4_frames_camera.py`）：W/S/A/D/Q/E 正反方向、Shift/Ctrl 油门增减、Z/X 满/零、
  Space 一次且 autoRepeat 忽略、多键、失焦清键、文本编辑屏蔽、改键冲突/取消；双环/右键相机拖动/
  滚轮/中键不 pan；设计手柄三个方向拖动/越界/核心拒绝回滚/发动机无手柄。
- 真实窗口设置截图 `10_flight_settings_rebind.png`（Space 改键与冲突提示，窗口内浮层）。

## 8. 防闪烁与渲染回归

- 复用 v3 防闪烁经验（详见 `reports/ui_redesign/v3/flicker_audit.md`）：高亮不共面（用材质着色）、
  透明羽流/烟尘不写深度、无硬灰锥、裁剪面随距离、QML 无 `Animation.Infinite` / 循环 Timer 刷新。
- v4 新增/改动的防闪烁措施：环 Canvas 仅在 gizmo 签名变化时重绘；HP/颜色/零件仅在 HP 或 COM 变化
  超阈值时重建场景图元；FX 仅事件驱动一次性生成，粒子透明度/尺寸按年龄连续变化后移除，不循环；
  行星轨迹/地球用一次性 Canvas 路径、清晰绘制顺序；所有 QML 页面静态检查通过 `QQmlComponent Ready`
  且圆角为 0（单测 `test_v4_design_and_shell.py`）。

## 9. 真实核心联调状态（本轮实测）

| 项目 | 真实运行结果 | 证据文件 |
|---|---|---|
| `craft-serve catalog` | `mvp_visible = [ctrl_uncrewed, engine_kerolox_liquid, tank_steel_kerolox]` | `real_core.json` |
| 真实分析 | `open_fixture_parts=3`；湿重 12,741.6 kg；干重 1,660.6；推进剂 11,081.0；推力 SL 91,281.77 N；Isp SL 150.61 s；TWR 0.7305；Δv_vac 6,184.60 m/s | `real_core.json` / 真实 controller 单测 |
| 真实 `set_property` | `nozzle_length_m` 0.78 → 0.88，`changed=true`，另存文件存在 | `real_core.json` |
| 真实 `EngineDriver` 首帧 | `first_frame=true`，`frame_name="Earth"`，`position_frame_m=[6371003.32,0,0]`（地心），`com_local_m=[0,-3.159,0]`，`altitude=3.3204 m` | `real_core.json` |
| 真实点火 | Space/queue_stage_activate 后 `engine_active=true`，`throttle=0.9994`，`thrust=91,215.6 N`（单次采样 91,256.5 N），`ambient=101,285.4 Pa`，`launch_clamp=true` | `real_core.json` |
| 真实 `trajectory` | `ok=true, frame="eci", history=5, predicted=2, altitude=3.32, speed=0, apo/peri=null` | `real_core.json` |
| 真实 `FlightPageController` | `service_ready=true`，正确读取质量/推进剂；`stageActivate()` 后 `engineActive=true`；轨迹刷新 `trajectory_ready_after_refresh=true` | `measurements.json.real_controller` |
| 真实 `DesignPageController` | `service_ready=true`，打开真实夹具/新建/节点添加储罐/`set_property`/`set_geometry`/另存均成功（新增单测覆盖） | `pytest_v4.txt` |
| 真实 fixture 起飞限制 | 海平面 TWR 0.73 < 1，核心 `launch_clamp=true`，点火后高度保持 3.32 m；完整上升/撞击/爆炸视觉链路使用 Mock 核心钩子（已明确标注） | `real_core.json`、`measurements.json` |

## 10. 测试、命令与当前结果

- 全量单测（无 `QT_QPA_PLATFORM=offscreen` 全局设置）：
  `& D:\app\Python312\python.exe -m pytest pcw_ui/tests -q`
  → **163 passed, 1 warning in 28.51s**（`reports/ui_redesign/v4/pytest_v4.txt`）。
  含 v3 旧测试基线（`test_ui_smoke.py`、`test_v3_audit.py`、`test_input_map.py` 等）与新增
  `test_v4_protocol.py`、`test_v4_frames_camera.py`、`test_v4_design_and_shell.py`。
- 单窗口 smoke（offscreen 自动化）：
  `py -m pcw_ui --mock --smoke --size 1440x900 --smoke-out reports/ui_redesign/v4/smoke.json`
  → `ok=true`，5 步页面切换、每步 1 个顶层窗口、0 个可见顶层 widget、设计 3 件、轨迹就绪。
- 真实窗口全链路证据：
  `& D:\app\Python312\python.exe -m pcw_ui.evidence_v4 --out reports/ui_redesign/v4`
  → 真实桌面窗口（1360×800 逻辑/dpr1.25，截图 1700×1000）13 张截图 + `measurements.json` +
  `geometry_plume.json` + `real_core.json` + `design_saved_v4.pcwcraft.json`。
  运行环境陷阱：旧 `pcw_ui.design --smoke` 需要真实显示渲染；不要在全局 pytest 环境设 offscreen
  （v4 smoke 子进程自行设置）。证据脚本的 `AppShell.start()` 阻塞 `app.exec()`，所有抓图/操作须在
  `start()` 前用 `QTimer.singleShot` 排程。
- 证据索引与逐张截图说明见 `reports/ui_redesign/v4/README.md`。

## 11. 未联调/降级项与需核心配合

1. **真实核心坐标契约**：真实 `position_frame_m` 是地心 ECI（约 `[6371003.32,0,0]`），而 v4 UI
   设计按“场景坐标 + 地心锚点平移显示”兼容；真实 `trajectory` 返回 `frame="eci"` 且 `apo/peri=null`。
   请核心确认 `position_frame_m` 与 `trajectory` 的冻结契约口径，或在 core 补齐 apo/peri/本地场景
   位置；UI 不做轨道计算，当前真实行星视图仅展示核心给的高度/速度和空 apo/peri 的 0.0 占位。
2. **真实夹具 TWR 与起飞**：`fixtures/crafts/mvp_v4.pcwcraft.json` 海平面 TWR=0.73（推力 91,281.8 N /
   湿重 12,741.6 kg），真实 `EngineDriver` 永远 `launch_clamp=true`、高度 3.32 m，因此真实核心
   不能产生上升/触地/爆炸事件链；本报告的真实核心证据只覆盖 craft-serve 全链路、飞行首帧、点火、
   轨迹查询与 controller 连接；完整首飞上升→摆管→行星→强制下降/爆炸截图/数值来自 **Mock 核心钩子**
   （截图与 `measurements.json` 已标注 `MOCK v4`/`mock_core_only`），不冒充实机联调。
3. **真实核心字段名差异**：真实 `CraftAnalysis` 使用 `twr_sea_level/total_thrust_sl_n/isp_sl_s/
   delta_v_vac_m_s/propellant_kg`（无 `twr` 顶层键）；真实 `Derived` 质量键为 `mass_kg`、推进剂在
   `resources`；UI 适配层已兼容并实测，但建议核心冻结文档/字段名与契约保持一致，避免其他消费者踩坑。
4. **真实 `Derived.engines[0]` 压力字段**：真实 controller 点火后遥测 `pressureText` 采样曾显示
   `Pe/Pa 0.000`（首帧退出压力未填充或帧未到），UI 原样显示不伪造；需核心确认首帧 `engine` 字段填充时机。
5. **FPV/FPS**：最近一次真实窗口 FPS 13.06（20 帧/1.531 s，dpr1.25，远程桌面合成 + 抓图调度），
   历史重复采集 8.96–41.58 波动；不声称稳定帧率，也未做 GPU 驱动级优化。
6. **1920×1080 实窗**：当前桌面逻辑分辨率限制（1360×800 逻辑，dpr1.25 抓图 1700×1000），
   本轮截图均为该真实窗口；1280×720/1920×1080 默认布局由单测几何断言覆盖（如有需要可补 offscreen
   仅布局证据，但不得当作 3D 视觉证据）。
7. **模型资产管线降级**：v4 任务允许不做 authored GLB；本轮发动机/圆台全部为参数化 Qt 图元，
   v3 的 `assets/models`、`geometry_check`、`preview_sheet` 保留为遗留/可选，不在 v4 运行时依赖。
8. **Mock 核心性质**：`v4/mock_core.py` 仅用于单测和证据演示（环境压随高度 8500 m 指数衰减、
   推进剂 2.5%/s 消耗、地面强制下降钩子、手动摆管锁），其数值（如压比 2.5836/88.1106、摆管 6.0/2.0、
   爆炸半径 97.70 m）不是物理预测；所有真实核心数值以 `real_core.json` 为准。

---

# PCWEngine 界面与交互设计规范 v4.1（真实窗口稳定 · 姿态轴转换 · 连续回转网格 · 整圈手柄 · 节点锁定）

> 本节为 `agent_docs/07_ui_fix_v4_1.md` 的实现说明，冲突处以 v4.1 修复单为准；前文 v4 设计继续有效。
> 证据与真实数字见 `reports/ui_redesign/v4_1/README.md`。

## 12.1 切页生命周期与关闭（U1）

- **原子化切页**：`AppShell` 切页时先把页面栈置空/卸载旧页 → 销毁旧页面控制器 → 缓存并更新 `rootContext()`
  包装对象后注入新 `backend` / `sceneBridge` / `layout` / metrics → 最后加载新页。旧页面不会绑定到新控制器。
- **页面显式注入**：`Scene3D.qml`、`ShapeNode.qml` 通过页面的 `sceneBridge` 属性取桥，不直接依赖可空全局 `bridge`；
  `DesignPageController` / `FlightPageController` 用 `Property("QVariant", ...)` 暴露 `sceneBridge`（PySide6 的 Python
  `@property` 不是 Qt Property，QML 读不到；也不可使用 `Property("QObject", ...)`，PySide6 会报无效属性类型），
  并以 `@Slot(int, int) resizeScene(w, h)` 转发 Viewport 尺寸。
- **帧回调清理**：`QtSceneView` 以同一个 bound slot 连接 `frameSwapped`，`close()` 可靠断开；`_on_frame_swapped` 先检查
  `_swapped_times` 是否存在；页面 `shutdown()` 先停计时器/断开信号再释放桥对象。
- **Canvas 字体与纹理枚举**：`Theme.canvasFont()` 对含空格的字体族加单引号；Canvas 字体族不写裸空格名；
  `PlanetView.qml` 纹理过滤只用已定义枚举（`Texture.Linear`），不使用未定义的 `LinearMipMapLinear`。
- **关闭顺序与 DrainViewport**：Qt 6.12 下卸载含 `View3D` 的页面后若立即退出窗口，stderr 可能出现
  `Pending resource cleanup queue not empty, but no RCI or window to clean it up!`。v4.1 采用：
  `AppRoot.qml` 的 `Loader { active: app.draining }` 在关闭阶段挂载 1×1 Offscreen `DrainViewport.qml`，
  `AppShell.close()` 置 `draining=True` → 泵出一帧 → 清空页面/拆控制器/清 context → `view.close()` → `view.deleteLater()`。
  **不通过关闭 Qt 消息处理器或压制日志消音**；运行期 50 次切页 0 警告、退出 stderr 0 字节。

## 12.2 ENU→渲染轴姿态唯一转换（U2）

- 核心 `Derived.attitude` 语义为 **craft-local → 当地 ENU**（X 东、Y 北、Z 上）；渲染世界约定为
  **X 东、Y 上、Z 南**。二者固定差一次绕 X 轴 -90° 的基变换：
  `quat_enu_to_render(q_enu) = R_x(-90°) * q_enu`。
- 唯一换算入口在 `pcw_ui/render/frames.py`：
  - `quat_enu_to_render(q_enu)`；
  - `attitude_render_from_core(derived)`（缺失/非法时返回单位四元数）；
  - `flight_page.py` 必须把该渲染四元数交给 `scene_adapter.set_v4_rocket_pose`，`scene_adapter` 不再做二次换算。
- Mock 核心的 `derived()["attitude"]` 也返回真实 ENU 语义（发射台竖直不是你单位四元数，而是 `R_x(+90°)` 映射），
  并经同一入口转换；真实核心发射台 `[0.70710678, 0.70710678, 0, 0]` 转换后为 `[1, 0, 0, 0]`，
  +Y 火箭轴在世界中 `[0, 1, 0]`，屏幕投影相对屏幕上方倾角 0.0°。
- 设计页无世界姿态，保持单位四元数。

## 12.3 连续回转网格（U3）

- `pcw_ui/v4/scene_adapter.py::_frustum_shapes()` 不再生成沿高度堆叠的 `#Cylinder`（无 1.03 重叠遮缝、无叠层）。
  控制舱、储罐等所有参数化圆台统一调用 `mesh.py::get_frustum_mesh(r_bottom, r_top, height, slices=64)` →
  `build_revolved_mesh(profile, derivatives, slices=n, cap_top=True, cap_bottom=True)`：
  - 周向 64 段（最低 48），2 个环（底/顶），侧面环共享顶点（128 个侧面顶点），侧面只做一条连续带；
  - 解析法线：`N ∝ (1, -dr/dy, 0)` 绕轴旋转并归一化，精确圆柱将 `ny` 归零避免负零；
  - 顶/底封口独立扇形三角扇，法线独立 `±Y`，顶点总数 258、三角形 256（64 段时）；
  - 等半径圆柱、非等半径圆台、圆锥端 `r_top→0` 共用同一管线；仅一个 `k=="mesh"` 形状，`gid=frustum:rb:rt:h:slices`。
- **Qt 6.12 几何对象生命周期**：`MeshLibrary.geometry(gid)` 每次 QML 求值返回新的 `QQuick3DGeometry` 并由库
  `setParent` 保活。若跨 Model/binding 复用缓存对象，重建后等半径圆柱可能绑定到失效对象而完全不可见
  （v4.1 真窗口回归实测定位并修复；不得用缓存单例直接回给 QML）。
- 钟形喷管 `get_bell_mesh` 使用 64 段（≥48），喉部/燃烧室/出口各环共享顶点、解析法线、无重叠带；发动机几何仍严格使用核心
  `engine_geometry` 与 `pivot/exit/dirs`，不为了外观改变核心语义。
- 手柄（橙顶环/蓝底环/高度线/最近命中点）是 QML 2D 叠加层，不属于网格；未选中不绘制；不再每层生成黄色块。

## 12.4 整圈圆环手柄与带符号限幅（U4）

- 选中零件的顶/底环按 64–96 段投影到屏幕形成折线（当前 96 段/97 采样点，首尾闭合）。
- **命中**：鼠标到投影折线的最短距离 ≤ 阈值（环 12 px、高度手柄 14 px）；环上任意方位（0°/45°/…/315°）均可按下进入
  `drag_mode="handle"`。悬停高亮最近命中点并切换抓取光标；左键命中环优先于选零件/轨道旋转，右键仍只做环绕。
- **径向拖动（带符号径向投影）**：按下记录环平面中心 `C`、轴心到命中点的径向单位向量 `d0`、初始半径 `r0`、
  初始鼠标射线在环平面的投影 `s0`。移动时求鼠标射线与环平面的交点 `H`：
  `s = dot(H - C, d0)`，`r_raw = r0 + (s - s0)`，`r = clamp(r_raw, r_min, r_max)`。
  **禁止用 `hypot`/无符号距离**；鼠标越过轴线到另一侧时 `r_raw` 为负直接钳到 `r_min`，手柄停在原 `d0` 方向边界，
  不翻面、不瞬移、不把零件轴心拉偏。越界只提示一次；拖动全程相机不变。
- **高度拖动（带符号竖直限幅）**：用带符号的竖直轴投影计算高度增量并 `clamp(h_min, h_max)`；只允许从未占用端沿远离已占用端方向拉伸，
  已占用端所在平面投影固定；拖动全程相机不动。
- 拖动预览、松开提交核心的返回值、overlay 手柄位置三者一致；核心拒绝时回滚到提交前几何并显示错误；Esc/取消选择/切页/失焦
  立即清理拖动状态与 overlay；属性面板实时显示当前预览值（只读/同步）。

## 12.5 节点占用锁定规则（U5）

- **规则**：连接节点只要被占用（本件通过该节点接父件，或已有子件接到该节点），该端即锁定：
  1. 不可调整该端半径；
  2. 该端平面不可被高度拉伸移动；
  3. 不显示/不响应可拖环，属性面板对应字段禁用并标注“已连接 · 锁定”。
- 只有空闲端可调：空闲端半径环可拖；高度仅能从空闲端向远离已占用端方向拉伸，已占用端保持固定；两端都空闲时顶/底半径均可调，
  高度默认从底端延伸（明确单端延伸，不同时移动两端）。
- 两端均占用 → 整个几何锁定，隐藏手柄、禁用字段，提示“两端均已连接，拆下任一端后可调整”；需先拆下子件（删除/移动/拆连后
  立即重算占用、刷新手柄与字段，不缓存旧状态）。
- **数据来源**：`_part_node_locks` 优先读取核心 `CraftAnalysis.parts[].node_occupancy`（`{"top":"occupied|free","bottom":...}`）
  与 `geometry_locks`（`{"top":bool,"bottom":bool,"height":bool}`），缺失时按 `connections / attach_parent / attach_node` 推导兼容；
  核心字段到位后以核心为权威（`occupancy_source="core"`）。
- **提交预检与核心校验**：UI `setGeometry` 先做锁定/范围预检，请求被拒时 revision/几何不变并提示原因。真实核心
  `craft-serve set_geometry` 已对已占用端返回 `ok=false, code="node_occupied"` 且不改变 revision；UI 不做本地 JSON 修改或物理计算。

## 12.6 行星视图与稳定性的 v4.1 补充

- 同一飞行页内 `ship / planet` 切换；行星视图显示地球球体、载具标记与核心 `trajectory` 查询返回的历史/预测轨迹及
  高度/速度/apo/peri，UI 不做轨道外推。
- 行星视图激活时飞船 `Scene3D` 隐藏，`FlightPageController._update_scene_visuals()` 在 planet 模式下不更新隐藏的 3D 绑定
  （避免 Qt 6.12 隐藏 View3D 的 fxChanged 重入导致抓帧死锁/崩溃）；模拟推进、HP/遥测、轨迹轮询保持运行，切回 ship 后下一 tick 恢复姿态/羽流同步。

## 12.7 v4.1 验收与证据（真实运行）

- 切页：真实窗口 10 轮 × 5 次 = 50 次切页，顶层窗口始终 1，`qt_warning_count=0 / qt_error_count=0 / python_exception_count=0`，
  `_swapped_times` 异常 0，场景 teardown 40 次帧回调全部断开，退出 stderr 0 字节（`page_switch_warnings.log`、`regression_window.json`）。
- 真实核心首帧（`pcw-headless.exe`）：`com_local_m=[0,-3.15958681,0]`、`position_frame_m=[6371003.3204,0,0]`、
  `attitude=[0.70710678,0.70710678,0,0]` → 渲染 `[1,0,0,0]`，主轴投影 `dx=0 px`、倾角 `0.0°`、质心锚点误差 `0.0 px`、
  单窗口（`real_core_orientation.json`、`real_core_first_frame.png`）。
- 圆台：`r_bottom=1.2, r_top=0.6, h=3.5` → 单一 mesh、64 段、258 顶点、256 三角形、`overlap_bands=0`、
  `no_cyl_stacked_shapes=true`；近景 `frustum_continuous.png`（真实窗口 + Mock 包）。
- 圆环：顶/底各 96 段/97 点，8 方位全部命中、8 px 外偏仍命中、20 px 外偏不误命中本环；径向/高度越界轨迹
  `max_axis_drift_px=0.000104`、`camera_unchanged_all_samples=true`、`bottom_plane_fixed_all_samples=true`。
- 节点锁定：Mock 演示锁定→拆件解锁→改空闲底端成功→锁定端拒绝；真实核心探针确认 `node_occupancy/geometry_locks` 与
  `node_occupied` 拒绝（revision 0 不变），`core_enforcement_pending=false`。
- 单窗口全链路（真实窗口 + Mock）：设计→保存→同窗试飞→Space 下一级→行星视图→地面撞击/爆炸→主页，5 个观测点窗口数恒为 1，
  `full_chain.ok=true`，Qt 警告/错误 0。
- 全量测试：`python -m pytest pcw_ui/tests -q` → **173 passed, 1 warning in 37.71s**（`pytest_v4_1.txt`）。
- 未完成/降级：真实核心 MVP 夹具海平面 TWR≈0.73、`launch_clamp=true`，真实核心无法产生离地上升与撞击爆炸，完整链路使用 Mock
  并明确标注；`position_frame_m` 为地心 ECI 的协议口径需核心确认；`MeshLibrary` 每次求值新建几何对象在当前范围内保活，
  长会话高频重建的原生对象回收可在 Qt 6.12 生命周期问题修复后优化。

## 13. UI v5：JNO 式三维设计器、多集合体、飞行 HUD 与统一星球 LOD

### 13.1 架构与单窗口

- `py -m pcw_ui` 仍只创建一个顶层窗口（`QQuickView`），主页/设计/飞行/demo 在窗口内按页面栈切换；设置/帮助/浮窗/确认均为窗口内浮层，不创建第二图形窗口或子进程窗口。
- 设计页 `DesignPageController` 与飞行页 `FlightPageController` 各自独立维护本地交互态（hover、拖动 ghost、相机、面板布局），共享同一个窗口壳 `AppShell` 与 `SceneBridge`；物理/几何/质量/控制量全部来自核心或同一契约的 Mock 适配器。
- v5 契约（`agent_docs/09_core_v5_sync.md`）：`assemblies`/`primary_uid`/`assembly_id`、`geometry_editability`、`geometry_locks`、`node_occupancy`、`set_geometry(auto_resize, extend_end)`、`detach_part`、无 `attach_to` 的自由 `add_part/move_part`、`remove_part` 默认保留子件为自由集合体、`catalog.properties`、`Derived.launch_site`、`Derived.controls.throttle`。Mock 适配器 `pcw_ui/v4/mock_core.py` 与真实核心保持同一语义；真实核心 v5 已联调字段：`catalog.properties`（控制舱 5 / 储罐 8 / 发动机 12 项）、parts 三锁字段、`node_occupied` 拒绝、`auto_resized_uids` 单跳同步、`detach_part` 自由集合体。

### 13.2 设计页布局与直接操控（JNO 式）

- 顶部工具栏：选择/移动、撤销、重做、自动调整尺寸开关、连接点、尺寸手柄、聚焦、保存、试飞；右上角垃圾桶；左侧零件库（3 个 MVP 零件始终完整可见）+ schema 属性面板；右侧分析/分级 + 集合体列表。所有面板直角、可拖动/折叠/隐藏/吸附并持久化，默认不铺满视口。
- 拖放：从零件库拖入 3D 跟随半透明 ghost；靠近兼容节点吸附并高亮（显示连接点开关），否则自由悬浮；松开一次提交核心 `add_part`（带/不带 `attach_to`）。移动已连接零件可重新吸附或拖成自由集合体；拖动过程不每帧提交核心，相机不动。Esc 取消。
- 删除：拖到垃圾桶或 Delete；主指令舱被拒并回弹；删除中间件后子件保留为自由集合体；撤销/重做还原完整几何与连接（核心 revision 事务）。

### 13.3 三类造型手柄（非圆环）

- 全部由核心 `parts[].geometry_editability / geometry_locks / node_occupancy` 与 shape 范围驱动，不用姿态橙/蓝环替代。
- 绿色轴向箭头：顶部向上/底部向下延长长度；已连接端锁定/禁用，`extend_end` 固定另一端；`set_geometry(height_m, extend_end="top"|"bottom")`；双端锁定只读并提示。
- 黄色中部平均直径手柄：`target = clamp((r_top_m + r_bottom_m)/2 + delta, 合法交集)`；一次提交 `set_geometry(r_top_m=target, r_bottom_m=target, auto_resize=开关)`，顶底同时设为目标值。
- 蓝色顶/底局部半径箭头：连接端半径始终可调；`auto_resize=true` 由核心在同一笔事务中只同步直接相邻接口（单跳、不递归），`auto_resize=false` 只改自身并显示 `interface_radius_mismatch` warning（不拒绝）。
- 带符号径向/轴向投影；越界与过轴钳制在边界（`r_min/r_max`、`h_min/h_max`），不翻面、不瞬移、偏移轴心；拖动中相机不动；松开一次提交，核心拒绝时回滚本地状态并显示错误。Mock 与真实核心均验证平均直径、半径越界钳制、auto_resize 单跳/关闭 warning、双端锁定/单端释放。

### 13.4 schema 属性面板

- 字段完全来自核心 `catalog.properties`（控制舱/储罐/发动机全部字段），按 group 分组；有 min/max 时生成滑杆 + 精确输入 + 单位；只读项灰显不可提交；`affects_physics=false` 标“外观”。
- `submit=="set_geometry"` 的 `r_top_m/r_bottom_m/height_m` 走 `set_geometry`（带 `auto_resize`，长度按可用端选择 `extend_end`；双端占用只读）；其余可编辑项走 `set_property`。发动机不提供自由造型手柄，只做参数面板（`max_gimbal_deg`、`nozzle_length_m` 等）；改喷管长度后模型与总高/质量由核心重新计算。
- 提交失败回滚，不残留本地假值。

### 13.5 多集合体

- 设计页右侧集合体列表显示主集合体与自由集合体（成员、质量、主/自由标记），场景中自由零件可见可选中并可聚焦。
- 飞行页自由集合体从 `Derived.assemblies` 独立下落/触地；事件流带 `assembly_id/free_assembly` 标识；主 HUD 质量/Δv/控制只统计主集合体（`primary=true`），不并入自由集合体。

### 13.6 飞行页：首帧、双环、真油门、HUD

- 真实核心首帧不再复用 Mock `PAD_TOP_Y=5.0`：由 `Derived.launch_site`（ground/pad altitude、earth_radius）、`position_frame_m`、`com_local_m`、`parts[].position_local_m/height_m/nozzle_exit_local_m` 推导箭体最低点与渲染台面/地面，场景偏移/台面/地面共用同一坐标基准；姿态唯一入口 `frames.attitude_render_from_core()` 将核心 craft-local→ENU 转为东/上/南渲染轴（Mock 同样返回 ENU 四元数）。
- 双环：蓝环以互补半圆补齐完整 360°；橙环按 `heading_world(az)`（az=0 北 -Z、az=90 东 +X）修正方位；四象限/8 方位及 4 仰角与核心目标一致；拖环任意位置设置目标 Az/El，release 提交核心。
- 真油门：启动向核心发送初始 `set_throttle(1.0)` 并只显示 `Derived.controls.throttle` 回读（缺省回退 engines[].throttle）；Shift/Ctrl/Z/X 走核心，待发/点火状态由核心回读；Mock 与真实核心均验证 initial/0/0.42/1.0/0 与 UI 完全一致。
- HUD：底部主仪表条（时间、高度、速度、垂直速度、姿态、分级、真油门百分比/条、主集合体质量、发动机状态）+ 默认折叠的详情浮窗；事件流/飞行数据/HP 为可折叠浮窗，不默认铺满。
- 撞击/爆炸：局部 3D 事件（火球/烟尘/碎片/残骸，由核心真实 `GroundContact/GroundImpact/PartDestroyed/PartDamaged/Explosion` 事件触发）；视觉火球半径相对核心爆炸参考半径做局部上限（2.6 m）以免包围相机，事件文本保留核心真实数值；无全屏纯色/土黄遮罩，双环随主载具状态更新，事件流完整显示核心真实事件。

### 13.7 统一 PlanetRenderer + LOD

- 飞船视图右下角星球上下文与行星视图共用 `pcw_ui/qml_v5/PlanetRenderer.qml`；LOD 由高度分档（L0 <50 m 地面/发射场，L1 <5000 m 低空/地平线，L2 <300000 m 中高空/曲率，L3 太空/完整星球）并带滞回。
- 程序化星球：确定性大陆/海洋/极冠/云带、昼夜明暗、Fresnel 大气边缘、太空星点；画布在 `lod/mode/payload` 变化时重绘（v5.1 修复）。
- 行星视图：核心 `trajectory` 的 ECI 历史/预测点在球面归一化投影（UI 不计算轨道）；低空自动切 `low_local` 局部放大并明确标注高度夸张 ×N；标签做屏幕空间避让不重叠；无有效 apo/peri 不造假标记。

### 13.8 v5 已知限制

- 飞船视图主 3D 场景（Scene3D 的地面/发射台）仍以发射场局部坐标系呈现，高空时只有右下角共享 `PlanetRenderer` 按 L0–L3 切换完整星球/轮廓；主场景尚未把平面地面替换为全屏程序化球面背景（08 第 5.1 节“飞船视图高空完整星球轮廓”部分达成：由共享 LOD 卡片体现，主视口仍显示发射场地形）。【已知降级，后续可在 Scene3D 增加星球背景层】
- Mock 高空 `mock_set_altitude` 会清空历史轨迹（`history_points=0`），预测点仍由核心 Mock 生成；低空局部放大有历史 2 点/预测 8 点。
- `impact_fireball/wreckage` 证据使用 Mock 事件驱动（真实核心当前 MVP 夹具 TWR≈0.73/发射夹持无法产生离地再撞击爆炸）；核心事件流、HP、局部特效链路与真实字段解析一致。
## 14. v6 交互修复（本轮）

- **造型手柄（v6 更新，覆盖 13.3 的多向版本）**：设计页不再生成/命中旧 360° 环与旧高度手柄，也不在点击轮廓或屏幕边缘时回落旧拖动。保留 2 个绿色长度箭头（连接端锁定灰显）、1 个屏幕右侧顶部蓝色半径箭头、1 个屏幕右侧底部蓝色半径箭头、1 个屏幕左侧中部橙色平均直径箭头。方向按相机投影的水平屏幕右向量计算，转动视角后仍保持左橙右蓝。
- **拖动反馈**：长度/半径/平均直径拖动以 0.05 m 为步进，相对按下起点量化避免按下跳变；拖动中 `_apply_v5_drag()` 修正根零件 `height_m` 并只调用 `refresh_v4_parts()` 刷新零件节点（不重载相机/发射台），锚定端、手柄点和 3D 零件同帧更新；释放才调用核心 `set_geometry`，核心拒绝时回滚。`auto_resize=true` 时直接相邻接口半径在预览中即时同步，合法范围取自身与邻居形状区间交集；关闭时不联动。
- **保存**：`fixtures/**` 打开为只读示例，永远不作为保存目标；「保存」默认写到 `文档/PCWEngine/designs/<craft>.pcwcraft.json`；新增「另存为…」文件对话框与可点击打开文件夹的保存路径显示；保存/另存为状态栏与 toast 显示完整路径。
- **飞行页**：`destroyed` 主零件从 3D 部件列表移除（HP 面板仍保留记录）；`showPanels()` 恢复浮窗总开关，浮窗菜单「显示」/「全部显示」先开启总开关；船体参数浮窗不再因行星视图被强制隐藏。
- **测试载具**：`fixtures/crafts/trainer_v5.pcwcraft.json`（真实核心生成，TWR 1.63、湿重 5717.4 kg、Δv 4371 m/s、无 interface warning），默认打开路径指向它。
- **验证**：`reports/ui_redesign/v6/` 包含真实窗口设计/飞行/真实点火截图、说明与 `pytest_ui.txt`（189 passed）。真实 3D 星球、真实比例轨迹与核心调试无限燃料尚未实现，见 13.7/13.8 已知限制。
