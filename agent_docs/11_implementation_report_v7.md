# 工程 A · v7 结构飞行损伤实现报告

依据：`agent_docs/10_flight_structure_damage.md`（v7）。范围仅工程 A；未修改星球/调试模式相关代码；未执行任何 git 提交或推送。

## 1. 修改摘要

### 1.1 核心层（`crates/pcw-core`，Rust）
- **新模块 `src/structural.rs`**：v7 结构损伤统一实现。
  - 数据：`ConnectionEdge`、`DestroyedPartRecord`、`DamageParams`；`edges_from_parts` 从零件装配关系构建连接边（`edge_id` 形如 `"0.bottom->1.top"`）。
  - **统一伤害入口 `apply_damage_queue`**（键 `(entity, assembly_id, part_uid)`）：发 `PartDamaged` / `PartDestroyed` / `Explosion`（带 `assembly_id`，非 0 集合体带 `free_assembly:true`）；同集合体爆炸二次伤害 + 近邻实体径向冲量；刷新 touched 集合质量后执行方案 A 拆分。`domain/ground.rs` 的 `apply_damage_queue` 改为委托该入口（保留旧调用签名）。
  - **方案 A 拆分 `split_primary_destroyed_parts` / `split_free_assembly`**：移除被毁零件并写入 `destroyed_parts` → 断相邻连接边（`reason_broken=cause`）与关节 → `builder::components` 求连通分量 → 含存活主控的分量保留 id 0（否则最重分量）→ 以旧质心输运速度场严格变换各新集合体质心位置/速度，角速度与惯量不变，重算质量/资源/发动机/参考面积 → 其余分量生成新自由集合体（`next_assembly_id` 单调递增）→ 发 `StructuralBreakup`（`source_assembly_id/removed_part_uid/components/edges_broken/cause`）后逐个 `ComponentSeparated`；仅单分量存活时不发拆分事件。
  - **碰撞形状**：每零件“锥形胶囊”（轴向 legacy Z，端点 `c ∓ Z·(h/2 − r)`，半径 `r_bottom/r_top`），`capsule_pair_contact` 用线段最近点解析解；集合体包围球宽相 + 零件胶囊窄相（同一集合体零件互不碰撞）。
  - **自由集合体积分 `step_free_assemblies`**：两体引力 + 集合体阻力（`reference_area_m2 = Σπ((r_top+r_bottom)/2)²`、`Cd=1.0`，加速度限幅 12g）+ 四元数姿态积分 + 球面地面多点接触顺序冲量（restitution/μ/slop/位置修正）；首次触地发 `GroundContact`（含 `free_assembly:true`, `assembly_id`），法向接近速度超阈值按 `max_hp` 分摊伤害进统一入口；`approach>0.6 m/s` 且去抖 ≥5 tick 发 `AssemblyCollision`（`b_kind:"ground"`, `b_assembly_id:null`, `a_assembly_id`, `a_uid`, `relative_speed_mps`, `impulse_n_s`, `point_frame_m`, `damage_hp`）；静止置 `on_ground` 并清速，离地 10 tick 重新武装伤害。
  - **主/自由集合体碰撞 `resolve_assembly_collisions`**：各集合体 6-DOF 刚体状态 + 宽相包围球 + 零件胶囊窄相 + 顺序冲量（`e=0.15`, `μ≥0.3`, 8 次迭代）+ 逆质量位置修正；`approach>1.0 m/s` 且去抖发 `AssemblyCollision`（`b_kind:"assembly"`, `b_assembly_id`），damage 经统一入口 `cause="assembly_collision"` 平均分给接触双方零件。
  - `simulation.rs` step 2.5/2.6 接入上述两函数（仅 ground 域存在时）。
- **状态/场景/派生物/事件**：
  - `state.rs`：`FreePartRuntime`（新增 kind/category/mass_kg/own_inertia/parent 信息/extra_resources）、`FreeAssemblyRuntime`（新增 `ang_vel_body_rad_s/inertia_body/joints/edges/destroyed_parts/reference_area_m2/drag_coefficient/control_capable/last_collision_event_tick/airborne_ticks`）、`Entity`（`connection_edges/destroyed_parts/next_assembly_id/collision_debounce`）；主控辅助 `primary_controller_uid/primary_controller_alive/controlled_assembly_id`。
  - `scenario.rs`：多集合体构建填充新字段，并以 `edges_from_parts` 初始化连接边。
  - `derived.rs`：`parts[]`（主集合体存活零件 + 被毁记录 `destroyed:true,hp:0,assembly_id:null,assembly_id_from,cause,destroyed_tick`）；`assemblies[]`（主/自由均含 id/primary/controlled/control_capable/controller_uids/alive/part_uids/mass/dry_mass/惯量/质心/位置速度姿态/角速度/最低高度/on_ground/参考面积/阻力系数/发动机数/`parts[]` 明细）；顶层新增 `controlled_assembly_id`、`primary_controller_uid`、`connections[]`。
  - `event.rs`：新增 `ASSEMBLY_COLLISION = "AssemblyCollision"`。
  - `domain/propulsion.rs`、`domain/flight_control.rs`：无控制集合体时推力 gate 为 0 / 跳过控制步；`simulation.rs` 对无控制集合体 `SendInput` 返回明确错误（`no controlled assembly (primary controller destroyed)`）。
  - `simulation.rs` capabilities features 新增 `structure_damage_v7/breakup_plan_a/free_assembly_6dof/assembly_collision/structural_derived_v7`。
- **协议**（`crates/pcw-protocol/src/protocol.rs`）：hello `capabilities` 新增 `structure:damage_v7`、`structure:breakup_plan_a`、`physics:free_assembly_6dof`、`events:AssemblyCollision`、`derived:assemblies_v7`、`derived:connections_v7`（仅追加，不改旧字段）。
- **测试**：新增 `crates/pcw-core/tests/v7_structural.rs`（6 个），更新 `v5_assemblies.rs` 对 `Explosion.free_assembly` 的契约断言。
- **证据生成器**：新增 `crates/pcw-core/examples/v7_evidence.rs`（真实核心公共 API 输出全部 JSON / perf 日志 / UI 真实夹具）。

### 1.2 UI 层（`pcw_ui`，Python/QML；只消费协议、Derived 与事件，不反向依赖核心物理）
- **360° 连续蓝色姿态环**（`pcw_ui/render/attitude_gizmo.py`）：新增 `blue_theta_from_ray` / `blue_theta_from_target` / `target_from_blue_theta` / `blue_ring_heading`，参数化 `(h(az0)·cosθ + Up·sinθ)`，θ 连续展开跨 ±90°/±180° 多圈不回卷；过天顶/天底后橙色环 az 立即翻 180°（`last_az` 处理极点定义，无 NaN）；保留旧 `drag_blue` 以兼容旧测试。`flight_page.py` 拖动蓝环走 θ 连续路径并立即重建环模型。
- **损伤叠加层（F6 / 顶栏按钮，默认关）**：`UiSettings` 新增持久化选项 `damage_overlay`（默认 `false`）；关闭时场景零件保持中性色不再因受损自动泛红；开启时按 Derived HP 分数对存活零件绿/黄/红着色并在 3D 投影位置显示世界锚定短标签 `HP xx% · 状态`；已毁零件从 3D 场景与叠加层移除，仅在 HP 面板留档；叠加层不写回核心。
- **点击零件详情（单个固定覆盖层）**：左键点击（非拖拽）通过场景屏幕空间拾取（`_scene.pick`）选中最前存活零件；悬停仅临时高亮；被毁零件不可拾取；详情列出名称/类型/所属集合体/HP/损伤百分比/状态/质量/控制归属/相邻连接边状态，以及“核心未单列推进剂”说明；点空白/关闭/重置清除；拾取不改变相机、不改变控制权、不影响物理解算。
- **多集合体场景渲染与 HUD**：`scene_adapter.py` 支持每零件可选渲染四元数 `_render_quat`；`flight_page.py` 仅从 Derived `assemblies[]` 重建主 + 全部存活自由集合体零件（`local' = R_p⁻¹(R_f·local_f + Δpos)` 与相对四元数 `R_p⁻¹R_f`，各集合体保留自身姿态），被毁零件不进入 3D 零件列表；HP 面板合并主/自由集合体存活零件并标注 `集合体 #id` 或“不属于任何集合体”；集合体/碎片面板改用全部 `assemblies`（主/自由、id、零件数、质量、控制中/无控、控制能力、控制器 uid、落地状态、迎风面积）；自由集合体质量不计入主 HUD。
- **失权状态**：以 Derived `controlled_assembly_id`/`control_authority` 为准；失权时隐藏蓝/橙姿态环与目标标记、清空环模型、HUD 顶栏显示“无控制 / 主控制器已毁”、停止发送油门/姿态/分级命令、不渲染燃烧尾焰。
- **事件文本**：新增 `StructuralBreakup`（来源集合体/移除零件/各分量主控标记与零件/断边数）、`ComponentSeparated`（新集合体/来源/零件/移除件/cause）、`AssemblyCollision`（双方集合体或地面、相对速度、冲量、损伤 HP、接触点）；`PartDamaged/PartDestroyed` 带 `assembly_id` / 原集合体；`GroundContact` 区分自由集合体触地。
- **Mock 适配**（`pcw_ui/v4/mock_core.py`）：仅作为 UI 测试替身补齐 v7 Derived 字段（controlled/control_capable/controller_uids/on_ground/controlled_assembly_id/connections），所有输出显式标 `core_mock:true`，不充当真实核心证据。
- **UI 测试**：新增 `pcw_ui/tests/test_v7_contract.py`（8 个）；更新 `test_input_map.py` 对新增 `damage_overlay` 默认选项的断言。
- **真实核心 UI 证据脚本**：新增 `pcw_ui/real_evidence_v7.py`；新增真实夹具 `fixtures/crafts/structural_v7.pcwcraft.json`（宽油箱横向 18 m 坠落，由真实核心探测生成并确认 tick 37 触发方案 A 拆分）。

## 2. 测试结果

| 套件 | 命令 | 结果 |
|---|---|---|
| 核心 + 协议 | `cargo test -p pcw-core -p pcw-protocol` | 通过：core 62（含 `v7_structural` 6/6、`v5_assemblies` 7/7）+ protocol 12，0 失败 |
| 核心证据生成 | `cargo run -q -p pcw-core --example v7_evidence` | 通过；生成本目录下全部核心 JSON、`perf_v7.log`（`wall_s=0.0185, us_per_tick=36.9`）及夹具 |
| 真实 UI 证据 | `& D:\app\Python312\python.exe pcw_ui\real_evidence_v7.py` | 通过：`ok=true`、`real_core=true`、4 张 1750×1055 真实窗口截图；Qt warning/error/python_exception 均为 0 |
| UI 全量 | `$env:PYTHONPATH='D:\PCWEngine'; & D:\app\Python312\python.exe -m pytest pcw_ui/tests -q` | **197 passed**, 0 failed（含新增 v7 契约 8/8） |

端到端真实窗口实测（`reports/structural_v7/structural_v7_ui_evidence.json`）：
- 叠加层：默认关；F6 开后 3 个零件标签 `HP 100% · 正常`；拆分后 2 个标签，已毁油箱不显示。
- 零件详情：真实左键点击命中屏幕空间最近零件（#2 发动机，`assembly_id=0`，`HP 700/700`），详情与连接边齐全，相机不动。
- 蓝环：拖动 θ=115° → `az=180°, el=65°`（翻 180°），`blueOk=true, orangeOk=true`，拖动不选中零件。
- 真实拆分：窗口内真实核心运行至 tick 37 触发 `StructuralBreakup`+`ComponentSeparated`，拆分为 `{id:0, 主, [0], controlled}` 与 `{id:1, 自由, [2], control_capable:false}`，`controlled_assembly_id=0`；3D 场景仅剩零件 `[0,2]`；事件面板文本全部为真实值。

## 3. 证据位置

全部在 `reports/structural_v7/`（说明见 `reports/structural_v7/README.md`）：
- 核心：`structural_breakup_evidence.json`、`free_assembly_6dof_evidence.json`、`assembly_collision_evidence.json`、`control_loss_evidence.json`、`determinism_evidence.json`、`perf_v7.log`、`perf_v7.json`、`fixture_probe.json`（均 `real_core:true`）。
- 真实窗口 UI：`structural_v7_ui_evidence.json`、`screenshots/real_v7_damage_overlay.png`、`screenshots/real_v7_part_detail.png`、`screenshots/real_v7_blue_ring_360.png`、`screenshots/real_v7_breakup.png`。

## 4. 未完成项 / 已知限制

1. **C ABI 未扩展**：`cabi.rs`/`schema.rs` 未新增 v7 字段；v7 字段仅通过 Rust 核心 ↔ JSON 协议/Derived 暴露。
2. **无 C 级控制权转移**：`control_capable` 仅作为 Derived 标记；本工程未实现切换受控集合体/手动转移控制权（需求仅要求失权后不再受控）。
3. **碰撞/气动近似**：零件碰撞为锥形胶囊近似，地面为球面点接触近似，自由集合体气动为 `Cd=1.0` + 迎风面积模型（非完整气动面元），发射台无圆柱碰撞体；无风/无升力等复杂气动。
4. **UI 详情推进剂字段**：Derived 未单独给出零件级当前推进剂余量，详情中该行显示“推进剂: 核心未单列”。
5. **编译告警**：`structural.rs` 仍有 7 个 dead-code/未用导入类 warning（不影响功能与测试），尚未清理。
6. **无头 CLI `--project flight_v7`**：未新增该特定命令行入口；真实 UI 改由真实夹具包 `fixtures/crafts/structural_v7.pcwcraft.json` + 现有 `serve`/`EngineDriver` 路径驱动并已产出证据。
7. **旧 UI 实机视频/鼠标自动化**：真实窗口证据为脚本驱动控制器鼠标/键盘路径 + 真实窗口抓图，未做人工长时间飞行录屏。
8. **未提交/未推送 git**（按用户要求）；工作区保留全部改动待审阅。

---

## 5. 工程 A UI 返修（按 `agent_docs/run_A_ui_fix.md`，未改核心物理语义）

### 5.1 修改摘要
- **飞行页浮窗拖动/持久化**（`pcw_ui/ui/layout_store.py`、`qml/FloatingPanel.qml`、`v4/flight_page.py`）：
  - `LayoutStore` 新增 `MIN_PANEL_Z=3` 与 `aliases` 解析（精确键→别名→去 `v5_` 前缀），默认值与持久化状态统一把 z 夹到 ≥3；`load()` 兼容旧别名键；`bring_to_front()` 对未知 id 不再返回 0 或降低层级；`setPanel`/`bringToFront` 对 `v5_*` 全部生效。
  - `flight_v4_panel_defaults` 补齐 `freeAsm`/`planet`，`FLIGHT_PANEL_ALIASES` 映射 `v5_telemetry/data/hp/stage/events/freeAsm/planet`；`FloatingPanel.bringToFront` 不再被压到 `viewMouse(z:2)` 之下，布局可落盘。
- **设计页预览左右同步**（`pcw_ui/v4/design_page.py`）：
  - 新增预览质量/容量/质心推算（公式对齐 `crates/pcw-core/src/v4.rs`，以核心基线比例校准），拖动 `_apply_v5_drag`/`previewProperty` 每帧重建 `_preview_parts`、摘要 `_summary/_summary_rows`、属性 `_inspector_groups` 与 3D 手柄标签；左属性值优先取预览 part（不再被 craft 文档缓存覆盖），新增只读“平均直径”派生字段；松手/失败/取消统一清 `_preview_com` 并恢复核心最终值；渲染帧质心在拖动中保持核心基线避免手柄/模型回跳，右分析显示预览质心。
  - `design_v4_panel_defaults` 与 QML v5 回退几何对齐（左侧零件库+属性，右侧分析+集合体），并加入 `DESIGN_PANEL_ALIASES` 使设计页 `v5_*` 浮窗 id 同样可持久化。
- **同批交互缺陷**：
  - `_handle_event` 末尾 `stateChanged.emit()`；`_consume_derived` 读取 `Derived.current_stage` 更新分级并在 HP/stage 变化时 emit，事件流/分级即时刷新。
  - 损伤叠加层改轻量混色（保留零件基础色，不再整船高饱和涂绿）；标签带边界估算与贪心避让（防互相重叠）；相机的 orbit/滚轮/复位/视图切换（切行星清空、回飞船恢复）后重算 HP 标签。
  - 悬停/选中改为 `V4SceneView.set_highlight_live` + QML `ShapeNode` 读取桥接 `selectedUid/hoveredUid` 实时高亮，不重建场景、不增加 `sceneVersion`；`ShapeNode` 使用 shape `ch` 高亮色。
  - 零件详情面板加入全尺寸 `MouseArea`（`acceptedButtons: Qt.AllButtons`, `preventStealing: true`），拦截点击/悬停/滚轮不穿透 `viewMouse`。
  - `attitude_gizmo.drag_blue()` 移除 ±90° 限制，改为 360° 连续 θ 展开；退化（侧视平面）回退使用全投影圆近邻并保留上一 θ 分支，修复 `blue_theta_from_ray` 回退仍 clamp 的问题。
  - 清理工程 A 相关 Rust warning：`structural.rs` 未使用导入/死函数/PartView 冗余字段/未用变量；旧 `simulation.rs::step_free_assemblies` 标注 legacy dead-code；`v7_structural.rs` 去掉多余 `mut`。`cargo check -p pcw-core -p pcw-protocol` 无 warning。

### 5.2 测试结果
| 套件 | 命令 | 结果 |
|---|---|---|
| UI 全量 | `$env:PYTHONPATH='D:\PCWEngine'; & D:\app\Python312\python.exe -m pytest pcw_ui/tests -q` | **207 passed**, 0 failed（含新增 `test_v7_ui_fix.py` 10 项） |
| 核心 + 协议 | `cargo test -p pcw-core -p pcw-protocol` | 通过：core 62 + protocol 12 = **74 passed**，0 failed |
| 编译检查 | `cargo check -p pcw-core -p pcw-protocol` | 通过，0 warning（库目标） |
| Release 核心 | `cargo build --release -p pcw-headless` | 通过（2m02s） |
| 返修真实窗口证据 | `$env:PYTHONPATH='D:\PCWEngine'; & D:\app\Python312\python.exe pcw_ui\real_evidence_ui_fix.py` | `ok=true`：设计页拖动左右同步/松手一致，飞行页同一浮窗连续 3 次拖动成功并落盘，3 张 1750×1055 真实窗口截图 |

### 5.3 证据位置
均在 `reports/structural_v7/`：
- `ui_fix_evidence.json`（真实核心 + 真实窗口，`ok=true`）、`ui_fix_evidence.log`
- `screenshots/ui_fix_design_drag_sync.png`（拖动中左属性/右分析/3D 手柄同步）
- `screenshots/ui_fix_design_after_release.png`（松手后与核心最终值一致）
- `screenshots/ui_fix_flight_panel_3drags.png`（同一 HP 浮窗连续 3 次拖动，z=15 高于场景层）
- `ui_fix_state/appdata/PCWEngine/layout_flight_v5.json`（3 次拖动后的持久化布局）

### 5.4 未完成项 / 备注
1. 原第 4 节编译告警项已清理（库目标 0 warning；`v3_ground_probe` 示例的 2 个遗留 warning 与工程 A 无关，未动）。
2. 旧的已知限制（C ABI、C 级控权转移、碰撞/气动近似、`--project flight_v7` 等）保持不变。
3. 未开始工程 B/C；未修改星球与调试模式；未提交、未推送 git。
