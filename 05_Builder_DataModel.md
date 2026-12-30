# 05 建造/拼接数据模型

## 模型
- 零件（Part）+ 连接图（Attachment Graph）+ 组合体（Assembly）。
- 玩家可自定义拼接、搭建整体结构；初版不做体素/CSG。
- 支持程序化生成零件描述（供 AI/工具生成）。

## 质量属性
- 由零件聚合：质量、质心、惯量张量、连接刚度。
- 断裂/解体作为事件，进入结构域。

## 资源
- 资源流图（燃料、电力、工质）与零件连接图关联。

## 与核心边界
- 核心接收“已装配实体描述”，不关心玩法语义。
- 建造 UI/玩法在上层，核心只做聚合与物理。

## 预算
- 连接图与聚合信息稀疏存储，支持 4GB 预算。

## 程序化零件与 per-placement 覆盖（2026-12-28）
- 原生载具格式 `pcw.craft/1` 与 `tools/pcwformats`（JNO XML 仅为 `tools/pcwformats/jno/` 中的临时导入适配器，详见 `docs/JNO_BRIDGE.md`）；核心与建造模型只依赖原生 `PartDef`。
- `PartPlacement.overrides`（全字段 `serde(default)`，旧场景缺省不变）支持在实例级覆盖 `dry_mass`、`size`、`resources`（按资源名的 `capacity`/`density`/`fill`）与 `engine`（`name`/`thrust_vac`/`isp_vac`/`propellant`/`thrust_dir_body`）；覆盖参与装配后的质量、质心、盒形惯量、资源与推进参数计算，不修改目录 `PartDef`。
- `craft.parts[].pos` 是视觉包围盒中心；`scenario.entities[0].parts[].pos` 是核心物理放置，两者通过 `uid`（0..N−1 连续、等于 `scenario` parts 下标）一一对应；`parent < uid`，`size=[dx,dy,dz]` 与 `rot=[w,x,y,z]` 均取 PCW 机体轴（+Z 向下）。当前物理仍为平移放置模型，旋转仅保留数据。
- 编辑态（未来 VAB/文档层，尚未实现）与飞行态分离：编辑只改原生包文档及由其生成的场景 `parts/overrides`，启动/重置时交给新的引擎会话；核心不感知编辑细节。

## v2 Builder/数据模型补充（2026-12-28）

- **原生五件（唯一目录事实来源 `PartDef`）**：`capsule_mk2` 950 kg（power 3.6e6/密度 0，无推进剂）、`crew_member` 80 kg
  （`metadata.render=false`）、`parachute_canister` 65 kg（`ParachuteSpec{canopy_area_m2:60, drag_coefficient:1.4}`）、
  `fuel_tank_medium` 420 kg（`kerolox` 6400 kg，密度 1）、`engine_chem_m2` 560 kg（130 kN/290 s/kerolox/AR8/Pc 4.320826 MPa/
  r_exit 0.17 m/design 2800 m/γ1.2/min throttle 0.4/摆管 ±8°、20°/s、响应 0.12 s/0.08 s）。
  旧 `engine_chem_m`（60 kN/345 s，无喷嘴）仍在目录兼容；`PartDef.nozzle_exit_radius_m` 顶层暴露，`PartDef.property_schema[]`
  为只读属性描述（`key/label/group/unit/kind/value/editable/advanced/options`，仅五个原生件有 schema）。
- **`PartPlacement` v2 字段**：`def/pos{xyz}/fill/parent`（`fill ∈ [0,1]` 仅缩放原生可消耗推进剂初始量，资源容量来自 `PartDef`）；
  旧 `overrides` 仅兼容保留，v2 编译产物不生成；装配 `AssemblyPart` 记录 `dry_mass/size/resources/engine/parachute` 与安装位置，
  质量/COM/惯量按当前资源分布与安装位置计算，燃料消耗后更新。
- **`stage_plan`（数组）**：`[{"index":0,"name":"第一级","actions":[{"type":"ignite_engines|shutdown_engines|deploy_parachute|jettison","parts":[uid...],"label":"..."}]}]`；
  `jettison` 预留、运行时不物理分离并产生 `StageActionSkipped`；`craft.stage_plan` 与 `scenario.entities[0].stage_plan` 保持一致。
- **多发动机/多资源流**：`Assembly.parts[]` 可含任意多 `engine` 件，各自独立 `EngineRuntimeState`；推进剂消耗按各台 `mdot`
  从共享资源池分摊（容量来自资源聚合，`consume_resource` 同步逐件镜像），耗尽自动熄火；未来多推进剂/交叉供油需扩展资源流图。
- **编辑/校验**：`tools/pcwformats/schema.py::validate_package` 校验原生包 v2 参数、无 per-instance overrides、`stage_plan` 数组结构、
  `jettison` 显式降级警告、scenario 与 package 一致性；`craft.warnings` 保留导入降级（`external_xml_bridge`、`stage_plan_generated`、
  `multi_body_merged` 等）。未来 VAB 直接编辑 `craft.parts[]` 与 `stage_plan` 后重新导出，不依赖任何外部格式。
---

## v3 目录节点/连接与数据模型补充（2026-12-29）

- **目录节点 `PartDef.attachment_nodes[]`**（`builder.rs`）：
  `AttachmentNodeDef { id, position_m: Vec3, normal: Vec3, radius_m, interface_type, accepts: Vec<String> }`。
  普通件自动生成 `top`（pos z=-hz，normal -Z，radius=max(hx,hy) 或 0.25 下限，interface `stack`，
  accepts `["stack"]`）与 `bottom`（z=+hz，+Z，`stack`）；`capsule_mk2` 额外 `interior`（位置 0，normal -Z，
  radius=max(0.6·r,0.05)，interface/accepts=interior）；`crew_member` 或 role `"crew"` 仅 `mount`
  （位置 0，+Z，`interior`）。`builtin()` 与 `PartDef::procedural` 自动填充，旧自定义零件可调用
  `ensure_attachment_nodes()`。
- **放置字段**：`PartPlacement` 新增 `uid: Option<u32>`（稳定实例 id，缺省按数组下标）、
  `parent_node: Option<String>`（父件连接节点 id）、`attach_node: Option<String>`（自身连接节点 id）。
  校验：uid 不重复、fill ∈[0,1] 有限、pos 有限、parent 存在且无环；`build_assembly` 按 uid 映射 joints。
- **装配字段**：`AssemblyPart` 新增 `parent_uid/parent_node/attachment_node`（均随 `Assembly::subset`
  保留；残骸仍能追溯连接关系）；`CraftAnalysis.parts[]` 同步暴露 `name/category/position_m/
  attach_parent/attach_node/attach_self_node/attach_children`。
- **craft.connections[]**：`{parent_uid,parent_node,child_uid,child_node,type}`，每个非根 part 一条；
  `type = "interior"` 当父/子节点属于 interior/mount，否则 `"stack"`。旧 packages 可省略；编辑器/编译器
  自动补全。节点推断（`craft-serve` 与 `tools/pcwformats/schema.py` 镜像）优先按位置残差 ≤0.05 m +
  accepts + 法向相反匹配，失败则按 dz 在 bottom/top 间兼容回退，外部 JNO 不兼容层级再最佳可用节点回退。
- **可编辑属性**：`property_schema` 首字段 `fill`（0..1，step 0.05，`editable=true`），其余属性只读；
  修改 fill 影响装配质量/惯量/推进剂质量/`CraftAnalysis`（v3 修正 wet_mass 使用实际 propellant 而非 capacity）。
- **惯量**：`Assembly.inertia` 为各件自身箱体惯量（`own_inertia`）加质心平移项
  `add_point_mass(m, d)` 的完整 3×3 张量，随燃料消耗/质量变化重算；rigid 地面求解直接使用完整 `I⁻¹`。
- 原生格式仍以 `pcw.craft/1` 为唯一第一方格式；JNO 仅临时桥接，不参与上述模型长期演化。

---

## v4 原生参数化零件与质量模型（MVP 三件套）

### 1. 参数化零件定义（`PartCatalog` / `mvp_visible=true`）
- `ctrl_uncrewed`（controller/command，圆台）：默认 `r_bottom=r_top=1.0 m, height=2.9 m`，范围 `r:0.15..5, h:0.30..20`，`editable_geometry=true`；默认干重 `522.446685 kg`，`max_hp=600`，`color=#8a9099`。壁厚 2 mm、端盖 3 mm、加强系数 1.10、航电 45 kg 的薄壁钢壳近似；`fill` 不适用；质心按圆台壳+端盖体积分布解析。
- `tank_steel_kerolox`（tank）：默认 `r_bottom=r_top=1.0 m, height=3.5 m`，范围 `r:0.20..5, h:0.40..20`，`editable_geometry=true`；默认干重 `678.191314 kg`，容量 `11080.979169 kg`，`max_hp=900`，`color=#c7d0da`。钢密度 7850 kg/m³、许用应力 120 MPa、设计内压 0.30 MPa、最小壁厚 2.5 mm、端盖 1.5t、附件系数 1.10、煤油+液氧密度 1015 kg/m³；`fill` 默认 1.0，可 0..1。
- `engine_kerolox_liquid`（engine）：固定基座 `base_height_m=0.75 m` + 可摆动喷管钟形；默认 `nozzle_length_m=0.78 m`，范围 0.30..2.0（步长 0.01）；默认干重 460 kg（基座 280 kg + 喷管 180 kg @ L=0.78/r_exit=0.55），`max_hp=700`，`color=#4b5563`；`editable_geometry=false`，但 `property_schema` 可编辑 `max_gimbal_deg`（默认 8，0..15，步长 0.5）、`nozzle_length_m`、`gimbal_rate_deg_s`（18，0..60）、`min_throttle`（0.05，0..0.8）；只读 `nozzle_exit_radius_m=0.55, vacuum_thrust_n=200000, vacuum_isp_s=330, base_height_m=0.75, pivot_offset_m=0.75, height_m=1.53, dry_mass_kg=460`。
- 默认 `EngineSpec`：`Kerolox-L`，`thrust_vac=200 kN`，`isp_vac=330 s`，propellant `kerolox`，面积比 `(0.55/0.12)^2=21.006944`，腔压 3.0 MPa，喷管长度 0.78 m，设计高度 3000 m，γ=1.2，min_throttle=0.05，响应 0.10 s，gimbal max 8°/rate 18°/s/响应 0.08 s，joint break_force 700 kN。
- 默认三件套 v4 craft-local 位置：控制器 `[0,0,0]`，储罐 `[0,-3.2,0]`，发动机 `[0,-5.715,0]`（height 1.53 时）；默认单级 `stages/stage_plan`：stage0 `ignite_engines` engine uid2，名称“第一级”，label“点火 主发动机”；connections kind stack。
- 旧目录（`capsule_mk1/mk2, crew_member, probe_core, fuel_tank_*, engine_chem_*, engine_electric/ntp/zpinch/ffre, parachute_canister, decoupler, battery, truss`）保留可加载/模拟，但 `mvp_visible=false`，不出现在新建设计目录；原 JNO XML 仅导入桥接。

### 2. 公式、质量预算与实时 COM/惯量
- 圆台几何：`V = (π h / 3)(r_b² + r_b r_t + r_t²)`，斜高 `s = sqrt(h² + (r_t-r_b)²)`；壳体积/端盖按薄壁近似；质量随几何变化，容量 `= propellant_volume × density`（按半径/高度受限内体积）；干重、容量、高度、枢轴/喷口、`eta_div`、有效推力/Isp 由 `builder::resolve_v4_part` 从几何解析，目录/`CraftAnalysis`/运行同一真源。
- 喷管长度物理：喷管钟质量随 `nozzle_length_m` 变化（默认基准 L=0.78 m 对应 180 kg，按线性/几何标度）；推力方向发散效率 `eta_div(L)`（当前默认 L=0.78 m 时 `0.937870694`），有效真空 Isp/推力与质量同时受 L 影响；L 同时决定外观 `height_m = base_height + nozzle_length`、枢轴 `pivot_offset=base_height`、喷口 `exit = pivot + L`（沿 -Y 局部）与 `Derived.engines[].nozzle_exit_local_m/thrust_dir_local/exhaust_dir_local`。
- 每物理步 `build`/`refresh_mass_properties` 按剩余干重 + 各储罐实时推进剂重算 `total_mass/com_local/inertia`（含各件圆台/箱体自身惯量与平移项），`Derived.com_local_m` 与 `CraftAnalysis.com_local_m` 使用同一瞬时 COM；燃烧/爆炸/断裂后自动更新。
- 推进剂/结构/连接：半径不匹配允许连接并产生 `validation.warnings[].code="interface_radius_mismatch"`，不阻断；连接节点界面半径记录在 `interface_radius_m`。
- 默认质量预算（真实 `craft-serve` 分析实测）：dry 1660.637999 kg，容量/满载 wet 11080.979169/12741.617168 kg；海平面真空推力 187574.138874 N / 海平面推力 91281.771498 N；Isp 309.497329 s（真空）/150.614923 s（海平面）；Δv_vac 6184.602586 m/s；海平面 TWR 0.730531；COM `[0,-3.15958681,0]` m；惯量对角 `[23817.5258,6237.6848,23817.5258] kg·m²`。
- 质量/几何假设与限制：薄壁钢壳 + 简化端盖/附件系数为游戏级参数化近似，不是 FEA/真实储箱优化；喷管长度质量标度与发散效率为工程近似；反作用轮不耗推进剂、力矩上限 (600,600,300) N·m；默认满载海平面 TWR<1 是物理喷管出口压力损失结果，不改推力/常数，UI 默认试飞需降低 fill（约 ≤0.69）或选择地面发动机。
