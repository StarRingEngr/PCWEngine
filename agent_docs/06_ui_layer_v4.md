# PCWEngine UI 任务书 v4（MVP）：单窗口页面、圆台三件拼装、质心锁定相机、行星视图与地面/爆炸反馈

> 本文件交给「UI / 视觉与交互」agent。请先完整阅读本文件，再阅读 `agent_docs/05_core_engine_v4.md` 第 2 节「v4 共享接口冻结」、`agent_docs/04_ui_layer_v3.md` 与现有 `pcw_ui/**` 代码、`reports/ui_redesign/v3/README.md`、`docs/UI_DESIGN.md`。
> **v4 与 v3 或更早文档冲突时，一律以本文件为准。** 你的方向是：把 v3 已经做好的单窗口能力收回来（**只有一个图形窗口，内部切页面**），围绕 MVP 三个参数化部件重做设计页，保留并复用 v3 已验证的相机、防闪烁、双环、渲染基础。架构上继续保持与核心解耦，且保留未来作为通用模拟器的扩展口。
> 你将与核心 agent 并行开工。第 2 节是冻结的共享接口；核心 v4 未完成时，你按契约写客户端/渲染路径，用文档化 mock 做单测，核心未提供的功能在真实应用里明确禁用/提示，不做假按钮、不伪造物理数值，最终联调后再更新证据。
> 保持 PySide6 + QtQuick3D；不照搬 Juno: New Origins 的界面/图标/资源，只借鉴其顺手交互方式。全 UI 直角（radius 0）、极简；不弹新图形窗口。

---

## 0. 所有权与边界

你拥有并只允许修改：

- `pcw_ui/**`（Python、QML、渲染、资产、测试、入口）
- `docs/UI_DESIGN.md`（更新为 v4 规范）
- `reports/ui_redesign/v4/**`（新证据；保留 `reports/ui_redesign/v3` 等旧目录不删）
- `requirements.txt`（非必要不加依赖）

绝对不要修改：

- `crates/**`、`tools/pcwformats/**`、`fixtures/**`、`scenarios/**`
- `agent_docs/**`、`06_AIAgent_Protocol.md`、`05_Builder_DataModel.md`、`04_DomainModels.md`、`12_OpenItems.md`、`docs/JNO_BRIDGE.md`、`reports/core/**`
- `README.md`、`HUMAN_TEST_GUIDE.md`
- 用户 JNO 存档目录（只读）
- 工作区中核心 agent 未提交改动

环境：Python 用 `py`（`D:\app\Python312\python.exe`，3.12.8）；`python` 不在 PATH；核心二进制为 `target/release/pcw-headless.exe`（或 debug），复用现有路径解析。硬件 RTX 3050 Laptop 4GB / i5-12500H / 16GB。

当前工作区已有 v3 UI 大量未提交成果（`pcw_ui/design`、`pcw_ui/flight`、`pcw_ui/launcher.py`、`pcw_ui/qml_design`、`pcw_ui/qml_flight`、`pcw_ui/qml_launcher`、`render/camera.py` 锁定相机、`RingsOverlay.qml`、`FloatingPanel.qml`、`flicker_audit.md` 等）。**不要回退或删除**；v4 是在其上的壳层/设计器/契约升级。旧的 `pcw_ui/design`、`pcw_ui/flight` 模块可以作为内部页面控制器继续演化，但默认图形入口只能有一个窗口。

---

## 1. 第一优先级：回到单窗口，内部页面切换

用户明确反感不断弹新窗口。v3 的“独立设计器/飞行器进程 + 独立窗口”方案作废；改为**单顶层窗口 + 页面栈**：

```text
py -m pcw_ui [craft路径]   # 唯一的图形入口，只创建一个顶层窗口
```

- 窗口内部页面：`主页/启动页` → `设计页` → `飞行页`。用 `StackLayout`/`Loader` 在一个根 QML 内切换，不创建第二个 `QQuickView`/`QWidget`/`QMainWindow`，不启动会弹窗的子进程。
- 主页包含：新建设计、打开原生载具（.pcwcraft/.json）、导入 JNO（调用 `tools/pcwformats` CLI）、最近/帮助；风格沿用直角极简，三/四个矩形入口即可。
- 设计页“试飞”：先在后台保存当前原生载具（可 `craft-serve save/save_as` 到临时/用户路径），再在当前窗口内切换到飞行页并加载该路径；飞行页返回按钮切回设计页，设计状态保留或可重新加载。**不再 `Popen` 一个图形飞行窗口。**
- 设置、帮助、确认框、错误提示、属性、Stage、事件流等全部是窗口内浮层或 `FloatingPanel`，不得用系统弹窗/独立窗口。错误确认用窗口内直角 modal overlay。
- 旧 `py -m pcw_ui.design` / `py -m pcw_ui.flight` 如保留，只能作为开发/测试用的无头或兼容入口，默认文档与用户只用 `py -m pcw_ui`；不允许它们成为 UI 主流程。旧的 `pcw_ui/launcher.py` 逻辑合并进主页页面。
- **逻辑分离保持**：主页/设计页/飞行页各自有独立 QML 页面、controller/view-model、输入映射；页面切换时销毁/重建活动页面 controller，不能再用一个巨型 `Main` controller 里的 `mode` 分支把全部状态混在一起。
- 后台进程不可见：设计页通过 `pcw-headless craft-serve` 通信；飞行页通过 `pcw-headless serve` 通信；这些子进程没有图形窗口。页面切换时管理它们的生命周期（设计页离开可保留或关闭 craft-serve；飞行页进入新建 driver、离开清理）。
- 主窗口标题栏/尺寸可保留常规系统窗口边框（不属于圆角限制）；窗口内部所有 UI 元素仍直角（`radius: 0`），仅 3D 双环/姿态仪圆形语义元素例外。
- 验收：运行 `py -m pcw_ui` 全程只存在 1 个顶层可见窗口（报告记录窗口列表/截图）；从主页→设计→试飞→返回→再试飞，无第二个图形窗口闪现或常驻。

---

## 2. v4 共享接口冻结（与 `05_core_engine_v4.md` §2 完全一致，UI 只读消费）

### 2.1 坐标与输入语义

- 对外协议、`CraftAnalysis` 几何、`Derived.engines[]`、事件坐标统一用 craft-local 右手系：**+X 右/东，+Y 上（鼻锥 +Y），+Z 后/南**。`North = (0,0,-1)`，`East = (1,0,0)`，`Up = (0,1,0)`。
- 方位角 `az` 自北顺时针；`az=0` → `(0,0,-1)`，`az=90°` → `(1,0,0)`；俯仰 `el` 向上为正；`dir = (cos(el)sin(az), sin(el), -cos(el)cos(az))`。
- 零件几何中心 `position_local_m` 以根控制舱几何中心为原点；接到接口节点时使用节点 `local_position_m`（相对零件几何中心）。
- 飞行视图相机锁定 **瞬时质心**：`Derived.position_frame_m` 是瞬时质心世界/场景坐标，`Derived.com_local_m` 是质心在 craft-local 的位置，`Derived.attitude` 是 craft-local→当地 ENU 姿态。
- 按键默认（KSP/JNO 习惯）：`W` 低头（俯仰下）、`S` 抬头（俯仰上）、`A` 左偏航、`D` 右偏航、`Q` 左滚转、`E` 右滚转、`Shift/Ctrl` 油门增/减、`Z/X` 满油门/关油门、`Space` 下一级；鼠标右键拖动环绕相机、滚轮缩放、`F`/双击复位视角、`Tab` 切换浮窗、`P` 暂停、`R` 重置（需确认/长按）。
- UI 必须只用一个坐标转换模块（如 `pcw_ui/render/frames.py` 或升级版 `coordinates.py`）做 craft-local ↔ render/ENU ↔ 屏幕投影；任何其他模块、QML 绑定不得自行交换 x/y/z 或取反。旧 v3 转换层全部迁移到新模块并删除重复实现。
- 必须为每个按键、每个手柄拖动、双环、相机拖拽建立“数值断言 + 截图”测试，覆盖正方向和反方向，防止按上反而向下、左右相反。拖动方向全部定义为“物体/手柄跟鼠标走”。

### 2.2 目录、制品与 `craft-serve` 客户端

- 启动/新建设计时调用 `craft-serve` 的 `catalog` op（**禁止再用 `serve --script` 作为目录来源**）；只展示 `mvp_visible:true` 的零件（`ctrl_uncrewed`、`tank_steel_kerolox`、`engine_kerolox_liquid`；中文名以核心返回为准）。旧 `capsule_mk2`、`parachute_canister`、`crew_member`、`fuel_tank_medium`、`engine_chem_m2` 等保留为遗留载具加载，不出现在新建设计零件库。
- 新建：`catalog` → `new {"controller":"ctrl_uncrewed"}` → 得到根控制舱和完整状态。
- 编辑操作：`add_part`、`set_geometry`（只对 controller/tank）、`move_part`、`remove_part`、`set_property`（`fill`、`max_gimbal_deg`、`nozzle_length_m` 等由 `property_schema` 标 `editable`）、`set_stage_plan`、`undo`、`redo`、`save`/`save_as`、`open`、`get_state`。所有成功操作返回完整 `craft`/`analysis`/`validation`/`revision/can_undo/can_redo`；UI 只渲染返回值。
- 连接半径不匹配：核心允许，不报错；`validation.warnings` 里如有非阻断提示，可在属性/校验区以小字显示，不能阻止添加或试飞。
- 核心 `craft-serve` 未就绪/二进制缺失：设计页显示明确的“核心编辑服务未就绪”并禁用修改，不得本地改 JSON 或算物理；核心完成后联调并更新报告。
- `fixtures/crafts/new.pcwcraft.json` 等旧夹具仍可打开；JNO 导入继续通过 `tools/pcwformats` CLI，再交给 `craft-serve open`。

### 2.3 `CraftAnalysis` / `Derived` / 事件字段

- `CraftAnalysis.parts[]`：`uid, def, name, kind, mvp_visible, position_local_m, r_bottom_m, r_top_m, height_m, attach_parent, attach_node, dry_mass_kg, propellant_mass_kg, propellant_capacity_kg, wet_mass_kg, hp, max_hp, destroyed, color`；发动机另有 `engine_geometry`（base/pivot/exit/nozzle 长度、半径等，名字见核心文档/协议）。顶层有 `com_local_m`、`inertia_local_kg_m2`、`total_mass_kg`、`dry_mass_kg`、`wet_mass_kg` 及原 `stages[]`。
- `Derived`：`com_local_m`、`parts:[{uid,hp,max_hp,destroyed,alive}]`；`engines[]` 至少含 `uid, active, throttle, thrust_n, mass_flow_kg_s, chamber_pressure_pa, exit_pressure_pa, ambient_pressure_pa, area_ratio, exit_radius_m, exit_velocity_m_s, design_altitude_m, propellant_kind, gimbal_pitch_deg, gimbal_yaw_deg, gimbal_saturated, gimbal_pivot_local_m, nozzle_exit_local_m, thrust_dir_local, exhaust_dir_local`。`thrust_dir_local`/`exhaust_dir_local` 是已偏转方向单位向量，尾焰与喷管直接使用，不要再自己反推。
- 事件：
  - `PartDamaged`：`{uid, def, hp, max_hp, damage, cause}`
  - `PartDestroyed`：`{uid, def, cause, position_local_m}`
  - `Explosion`：`{uid, def, position_local_m, radius_m, propellant_mass_kg, energy_j, blast_impulse_n_s}`
  - `GroundContact` / `GroundImpact`：`points[]` 含 `part_uid`、`position_local_m`、法向/冲量；旧字段兼容可忽略
  - `StructuralBreakup` / `ComponentSeparated` / `Landed` / `Liftoff` / `StageActivated` 等沿用
- `control_authority` 由存活且连接的控制舱决定；发动机 `active` 只由玩家/分级、推进剂、发动机 HP、供料连接决定。**UI 不得因为 `crashed`、`Landed` 或触地自行把油门/发动机/控制显示成关闭**；若核心报发动机关闭，事件流显示核心给出的真实原因（推进剂耗尽、部件损坏、玩家命令等）。

### 2.4 `trajectory` 查询

- 飞行页行星视图需要时发 `{"query":"trajectory","entity":1,"history_seconds":600}`；结果含 `earth_radius_m, mu_m3_s2, position_eci_m, velocity_eci_m_s, altitude_m, speed_m_s, apoapsis_altitude_m, periapsis_altitude_m, history[{t_rel_s, position_eci_m}], predicted[{t_rel_s, position_eci_m}]`（`predicted` 可能为空数组，UI 必须容忍）。
- UI 不做轨道力学计算：地球球体按 `earth_radius_m` 缩放，轨迹点按核心给的 ECI 坐标归一化绘制；apo/peri 直接显示核心值；不要自己算 `v²/2-μ/r`。

---

## 3. 相机：飞船视图锁定瞬时质心

v3 的 craft-fixed 相机继续保留并升级锁定点：**当前飞行器瞬时质心**。

- 渲染坐标架原点 = 当前 `Derived.position_frame_m`（瞬时质心世界/场景坐标）；每帧将环境（地面/发射台/塔架/烟尘/粒子）整体平移 `-com_world`；箭体根节点固定在渲染原点，只更新姿态与 parts 的 `position_local_m - com_local_m`。
- `com_local_m` 随推进剂消耗变化，应沿姿态时间线做插值/平滑（只插值质心局部偏移，不做相机目标滤波）；相机目标始终是渲染原点，不再读取控制器中心或任何世界位置。
- 飞行锁定相机只允许用户右键环绕（yaw/pitch）和滚轮缩放；`F`/双击只复位环绕角与距离。禁止：world pan、`focus_lift`、随高度变化的动态俯仰/地面推相机、相机 shake（至少默认 off）。
- 注意：控制舱不是相机锚点了；控制舱和其他零件都按 `part_local - com_local` 相对质心摆放；核心输出的 `position_frame_m` 必须按质心解释。若核心尚未按此更新，联调前先在 mock 中验证，真实应用里在诊断信息标注 `core_com_contract=false`，不要用本地估计长期替代。
- 验收：完整首飞（含起飞、转向、关机、触地/爆炸）至少 600 帧，火箭质心锚点在屏幕上最大误差 ≤0.05 px（应为 0），速度突变/掉帧/推进剂消耗不抖动；相机视角仅随用户输入变化。保留 v3 的 `camera_anchor_trace` 验证方法并新增“燃料消耗质心移动”工况。

---

## 4. 设计页：三件圆台图形化拼装

设计页必须比 v3 好用得多，核心是直接 3D 拼装 + 参数手柄，整体操作接近 JNO 的顺手之处。

### 4.1 布局与零件库

- 单窗口内设计页面：大 3D 视口铺底；零件库浮窗/面板只显示 `mvp_visible` 三个矩形入口（无人控制舱 / 钢制煤油液氧储罐 / 煤油液氧液体发动机），带简单几何图标或文字；不做搜索分类、复杂折叠树。
- 属性/参数浮窗、Stage 浮窗、校验/统计浮窗继续用 `FloatingPanel`（圆角 0、可拖动/折叠/隐藏/置顶/吸附、布局持久化）；默认布局清爽，不挡中央箭体。
- 3D 视口展示由核心几何生成的低模多边形箭体：零件按 `position_local_m` 和 `r_bottom_m/r_top_m/height_m` 绘制圆台（侧面环带 + 端面/盖），连接处半径不一致就形成自然台阶，不要添加装饰适配环；控制舱、储罐、发动机采用中性区分色（钢灰/深灰/金属棕等），颜色读 `color` 字段但不做涂装编辑器。
- 3D 视口相机：设计模式自由环绕（右键）、平移（中键）、缩放（滚轮）、`F` 聚焦整箭/选中件；点击零件选中；点击空白取消选中。

### 4.2 添加、移动、节点吸附

- 从零件库点击或拖出零件 → 3D 中出现预览/ghost → 悬停在目标零件可用 `attachment_nodes` 上显示高亮与轴向预览 → 松手/点击确认调用 `add_part`（默认把预览几何参数也传给核心）。没有选中节点时：只有空载具可放控制舱根；已有根时提示先选连接节点。
- 添加储罐/发动机只能吸附到节点（根控制舱建立后）。MVP 默认只显示轴向 `top`/`bottom` 节点；未来节点由目录返回，UI 不写死。
- 节点半径与零件端半径不一致允许连接，不阻止；如果 `validation.warnings` 有非阻断提示，状态栏/校验里显示短文案。
- 选中已有零件可 `move_part` 到另一个兼容节点；`remove_part`（有子件确认级联，窗口内直角确认条，不弹系统窗）；`undo/redo`（Ctrl+Z / Ctrl+Y 或 Ctrl+Shift+Z）。

### 4.3 圆台手柄与属性编辑

- 选中控制器或储罐时，在 3D 中显示可拖动控制点/手柄：
  - 顶面圆环/边缘手柄：径向向外拖增大 `r_top_m`，向内拖减小（最小/最大值来自目录 `shape`，到边界停住并提示）；
  - 底面圆环/边缘手柄：径向拖动改 `r_bottom_m`；
  - 侧面/顶部竖直手柄（或端面上下拖）：上下拖动改 `height_m`（向上拖增高）。
  - 拖动过程可用便宜的本地预览；松手或节流（约 50–100ms）调用 `craft-serve set_geometry`；核心返回后用返回值重建几何与统计，不保留未确认的本地尺寸。核心报错时回滚显示并提示。
  - 改变高度/半径后，零件自动沿轴重新贴合连接节点（由核心返回位置）。
- 选中发动机时**不显示可自由捏外形的 3D 手柄**；显示参数面板，数据驱动生成 `property_schema` 可编辑项，至少包括 `max_gimbal_deg`（摆管最大角）和 `nozzle_length_m`（喷管长度）；当前摆管角/限幅/喷管预览在 3D 中体现（外观由返回的 `engine_geometry` 生成，喷管长度改变后由核心重算质量与 Isp）。
- 属性面板按 `group` 折叠，常用项展开、`advanced` 折叠；键入/滑块按 `min/max/step/kind` 校验；`fill`、`max_gimbal_deg`、`nozzle_length_m` 等提交调用 `set_property`；不可编辑项灰显只读。
- 统计/校验浮窗实时显示核心返回的：干重、湿重、总重、推进剂质量/容量、质心位置（可显示相对控制舱中心高度）、推力、Isp、TWR、Δv、各级分析、每件 HP；以及 `errors/warnings`。全部来自核心；不要自己算物理。

### 4.4 Stage、保存、试飞

- Stage 浮窗按核心 `stage_plan` 显示/编辑级与 `ignite_engines` / `shutdown_engines` 动作（MVP 默认单级点火；不提供降落伞动作入口；未实现的 `jettison` 不做可点按钮）。
- 保存/另存为写入 `.pcwcraft.json`；未保存标记清晰；`试飞` 前自动保存到用户临时/最近路径（或提示选择），再在同窗口切到飞行页；核心未就绪时禁用试飞/保存并说明。
- `Ctrl+T` 试飞、`Ctrl+S` 保存、`Ctrl+Z/Y`、`Delete`、`Tab` 面板、`F` 聚焦；快捷键不要被浮窗或按钮焦点吞掉。

---

## 5. 飞行页：飞船视图、行星视图、反馈与无干预

### 5.1 飞行页布局

- 单窗口内飞行页面：3D 视口铺底；遥测、事件流、Stage、设置、帮助等仍用窗口内 `FloatingPanel`（直角、可拖动/折叠/隐藏/置顶/吸附、布局持久化），提供一键干净视口（`Tab` 或按钮）。
- 最简固定 HUD 只保留关键读数：高度、速度、垂直速度、油门、当前级/下一级、发动机状态；直角极简，不闪烁、不循环动画。
- 视角切换按钮/键：`飞船视图` ↔ `行星视图`，同一窗口同一 flight controller 内切换，不新建窗口。`飞船视图` 使用第 3 节质心锁定相机。

### 5.2 行星视图（Earth）

- 使用核心 `trajectory` 查询结果渲染：
  - 完整地球球体（半径按 `earth_radius_m`，缩放到可看范围），低模经纬球 + 简单海陆/云层程序化贴图或内嵌低清 equirectangular 贴图，带简单大气边缘/外侧淡蓝壳、昼夜光照；星空背景；不需要太阳系其他天体。
  - 载具当前位置标记（按 ECI 向量归一化到行星坐标）、历史轨迹线（`history`）、预测弹道/轨道线（`predicted`，若为空则只画历史并在小字注明预测不可用），发射点/近地点/远地点可选标记；高度/速度/apoapsis/periapsis 读数直接取核心值。
  - 相机可在行星视图拖动环绕/缩放（观察地球与轨迹），不锁定飞行器质心；切回飞船视图恢复质心锁定相机状态。
- 若核心 `trajectory` 未就绪：行星视图显示地球和“轨迹服务未就绪”的明确提示，不自己用 UI 算轨道；核心完成后联调。轨迹线/球体不得因透明重叠产生闪烁（不写深度/清晰排序/一次性绘制 Canvas 或 3D line）。
- 飞船视图的天空/地平线在高空可随高度优化（可选，但不得影响相机稳定和帧率）。

### 5.3 发动机、HP、碰撞、爆炸反馈

- 发动机必须有视觉层级：固定基座（推力架/万向节座/动力头） + 可摆动下部（燃烧室+喷管）；每台发动机按核心 `Derived.engines[]` 的 `gimbal_pitch_deg/gimbal_yaw_deg/gimbal_pivot_local_m/nozzle_exit_local_m/thrust_dir_local/exhaust_dir_local` 旋转与定位尾焰；喷管长度由 `engine_geometry` 生成（低模旋转体，不做自由造型/装饰管线）。喷管出口半径与尾焰半径/起点对齐；尾焰按核心压比数据驱动，保持 v3 防闪烁材质设置（透明不写深度、软边、无硬灰锥）。
- 选中/遥测中显示每个部件的 HP 条/数值（`Derived.parts[]`），部件受损变色或状态文字；设计中不预先扣 HP。
- 地面碰撞：事件流按真实核心事件显示 `GroundContact`、`GroundImpact`（含法向速度、接触点、是否击毁）、`Landed`（含倾角，侧躺如实显示）、`PartDamaged`、`PartDestroyed`、`Explosion`、`StructuralBreakup`、`ComponentSeparated`；不要显示不存在的冲击/着陆。若旧核心仍有 T0 假事件，先按核心 v4 联调解决，不在 UI 里编造。
- 撞击特效：根据 `GroundContact/GroundImpact` 的 `points[].position_local_m` 和 `part_uid`，在对应零件接触点附近生成短促尘土/火花；`Explosion` 在 `position_local_m` 生成一次性火球+烟+碎片粒子（半径参考 `radius_m`，不循环闪烁）；只做视觉，不改变物理/相机，不引入抖动。没有事件不播特效。
- **不要自动关发动机/自动锁控制**：UI 的油门/开关/发动机状态只反映核心状态与玩家输入；核心未报发动机关机时 UI 不得自行显示归零或发出关机命令。玩家可在触地后继续给油门；若核心因部件损坏/无推进剂关断，要显示具体事件原因。Stage/点火只由玩家按 `Space` 或 Stage 面板触发，不自动切级、不自动复位、不自动改时间倍率（重置 `R` 需玩家确认）。

### 5.4 操作与输入

- 默认键位按 2.1；飞行页要拦截快捷键，`Space` 只触发下一级，不能被获得焦点的 QML 按钮再次触发；输入框编辑时暂时屏蔽飞行键，失焦恢复；支持多键同时按住、忽略自动重复、失焦/切页时清空按键状态防卡键；姿态键按住改变目标、松开保持，只在变化时发给核心。
- 右键拖动环绕相机（拖拽方向按“画面跟手”统一测试）；滚轮缩放；左键拖橙环/蓝环改目标方位/俯仰（双环继续用 v3 已修正的真实 3D 竖直蓝环几何，不 billboard，核心 `attitude_target` 为唯一真值，方向符号按 2.1 重测）。
- 帮助浮窗显示当前键位；设置浮窗可改键并检测冲突，窗口内展示，不弹系统窗口。

---

## 6. 复用、清理与视觉规范

- 保留 v3 经验证可用的：质心/固定帧相机思路、双环正确几何、`FloatingPanel`、防闪烁修复（高亮不共面、透明不写深度、阴影/裁剪面/AA/QML 刷新审计）、低模几何检查工具；逐项回归确认仍有效。
- 建模改为**参数化低模多边形**：控制舱/储罐由圆台/旋转体生成网格，发动机由固定基座 + 摆动钟形喷管生成；不做装饰性高模、不做 authored GLB 必需流程（v3 的 `assets/models` 管线保留为遗留/可选，MVP 不依赖）。材质先用少量纯色 Principled 材质；UV 可生成但暂不要求贴图；`color` 字段预留，不做涂装 UI。
- 视觉验收仍是：UI 全部直角、极简、无闪烁；单窗口；相机零抖动；按钮/面板不拥挤；浮窗不挡关键操作；1280×720 与 1920×1080（真实窗口受屏幕限制时可用 offscreen 仅作布局证据并如实标注）。
- 旧 v3 多窗口启动器/入口不要直接删代码，可改为兼容/测试用途；但不要有任何路径从主流程弹出第二个图形窗口。

---

## 7. 验证与证据

在 `reports/ui_redesign/v4/` 生成真实证据：

- 运行：`py -m pytest pcw_ui/tests -q`；`py -m pcw_ui` 的单窗口 smoke/自动化（记录顶层窗口数量=1、页面切换、无系统弹窗）；设计页/飞行页/行星视图/爆炸链路记录。
- 截图至少覆盖：
  1. 唯一主窗口主页（直角）；
  2. 设计页默认状态：三个 MVP 零件入口、控制舱+储罐+发动机；属性/Stage/统计浮窗；
  3. 添加储罐/发动机到场（含半径不匹配但成功连接）、顶/底半径手柄与高度手柄拖动前后、数值/干重/湿重/容量/质心统计更新；
  4. 发动机参数面板修改 `max_gimbal_deg` / `nozzle_length_m` 后的外观与 Isp/质量变化；
  5. 同窗口点“试飞”后的飞行页（证明没有第二个图形窗口），返回设计页状态；
  6. 飞船视图（质心锁定）首飞/转向/推力摆管截图，含 5–6° 摆管与尾焰；
  7. 行星视图：地球、载具标记、轨迹弧线（历史/预测加区分）、apo/peri 读数；亚轨道抛物线或回落；
  8. 地面碰撞→HP 损伤→部件损毁/储罐爆炸/残骸的事件流与视觉截图；
  9. 触地后发动机保持燃烧/油门的测试证据（证明无自动关断；若核心未完成则标注未联调）；
  10. 键盘符号测试记录（W/S、A/D、Q/E、手柄拖动方向、双环/相机拖拽的数值断言）；
  11. 1280×720 和 1920×1080 布局；浮窗拖动/折叠/布局持久化；防闪烁回归。
- 相机证据：完整飞行 ≥600 帧质心屏幕锚点误差报告（max/mean/std），含燃料消耗质心移动、卡顿/阶跃；设计器相机自由但不得影响飞行。
- 单窗口证据：自动化记录主窗口句柄列表/`QApplication.topLevelWidgets()` 数量；测试期间不得出现额外可见顶层窗口。
- 所有数字来自真实运行；核心未就绪项如实列“未联调/降级”，不伪造。

---

## 8. 验收清单（交付前逐条确认）

1. `py -m pcw_ui` 只创建一个顶层图形窗口；主页/设计/飞行全在窗口内切换；无第二个图形窗口、无系统弹窗；设置/帮助/确认全是窗口内浮层。
2. 所有 UI 控件/面板直角（除 3D 环/姿态仪圆形语义）；浮窗可拖动/折叠/隐藏/置顶/吸附/布局持久化；视觉极简、无明显闪烁。
3. 设计页只显示 3 个 `mvp_visible` 零件；可通过 `catalog`/`new`/`add_part`/`set_geometry`/`move_part`/`remove_part`/`set_property`/`set_stage_plan`/`undo`/`redo`/`save` 完成拼装编辑；JNO/旧载具仍可打开；UI 不本地算物理/不改 JSON/不解析 XML。
4. 控制舱/储罐有 3D 顶/底半径与高度手柄，拖动方向正确且提交核心；连接半径不匹配允许；发动机只通过属性面板改参数（尤其最大摆角、喷管长度），无自由造型手柄。
5. 飞行视图相机锁定**瞬时质心**；无 pan/focus_lift/动态俯仰/地面推相机/shake；≥600 帧质心锚点误差 ≤0.05 px，燃料消耗和速度突变不抖。
6. 飞行页同一窗口内可切换行星视图：地球球体、载具标记、核心给出的历史/预测轨迹和 apo/peri 数据；无轨迹服务时明确提示且不自己算轨道。
7. 发动机固定基座 + 摆动下部正确显示，按核心摆角/喷口/方向向量旋转，尾焰跟随；喷管长度参数影响外观与核心性能；低模多边形，无装饰高模依赖。
8. 地面碰撞/HP/爆炸按核心事件显示；接触点火花、爆炸火球/烟/碎片一次性、不闪烁；UI 不因触地/`crashed` 自动关发动机、锁姿态、复位或切级。
9. 键位/鼠标/双环/手柄方向全部符合第 2.1 节并具备自动化数值测试；多键、失焦、浮窗不抢焦点，可改键并显示帮助。
10. 旧 v3 可复用能力回归通过（双环、防闪烁、模型/几何检查、Stage 点火、设置等）；旧代码/旧测试尽量保留，不直接删除不补。
11. 工作区不改任何核心/格式/任务书文件；不要 git commit/push；最终汇报改动摘要、真实测试命令与结果、未联调/降级项、核心需配合点。