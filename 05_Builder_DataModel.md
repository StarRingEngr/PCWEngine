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
