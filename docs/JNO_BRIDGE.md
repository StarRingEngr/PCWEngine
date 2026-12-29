# JNO XML 临时桥接层与 `pcw.craft/1` 原生载具格式（v2，2026-12-28）

> **自研优先原则**：`pcw.craft/1` 是 PCWEngine 自己的原生载具格式，面向自研编辑器、自研载具库与运行时；
> 外部 SimpleRockets 2 / Juno（JNO）XML 兼容只是**临时导入桥接**，不能反向决定核心架构。
> `crates/pcw-core` 不包含任何 JNO 零件类型名或专用字段；JNO 知识全部限制在 `tools/pcwformats/jno/`、
> `fixtures/`、本文档与 `reports/core/`。本文档描述 v2 桥接语义，**取代** v1 的 JNO 质量/性能标定与 per-instance overrides 方案。

## 1. 定位、目录与退出策略

- `pcw.craft/1` 原生包结构：`{"format":"pcw.craft/1","craft":{...},"scenario":{...}}`。`scenario` 是完整 PCW 场景 JSON，
  可直接交给 `pcw-headless serve` 或运行时加载。
- 原生核心只认识原生概念：`PartDef`（`capsule_mk2` / `fuel_tank_medium` / `engine_chem_m2` / `parachute_canister` /
  `crew_member` 及原有内置件）、`PartDef.property_schema`（只读属性描述）、`PartPlacement`（`def/pos/fill/parent`；
  旧 `overrides` 仅保留反序列化兼容）、`stage_plan`（数组 `[StageDef,...]`）、`Query::CraftAnalysis`、`Query::StagePlan`、
  `Derived` v2 派生字段、`flight_control`/`atmosphere.aero_model="full"` 域配置。
- `source`（`native | jno-xml | scenario`）、`source_ref`、`source_meta` 仅作来源标签/诊断透传；核心逻辑不读取。
- **退出策略**：自研编辑器能直接编辑/保存 `pcw.craft/1` 后，可删除 `tools/pcwformats/jno/`、`fixtures/jno/` 与本文档，
  核心、原生包、场景与 UI 仍完整自洽（`source_meta.raw_xml` 仅为可选透传 blob）。
- 目录：
  - `tools/pcwformats/`：`schema.py`（离线原生参考镜像 + 原生包校验/摘要）、`benchmark.py`（v2 基准与喷口表）、
    `__main__.py`（CLI：compile/inspect/validate/export/coverage/scenario/benchmark）。
  - `tools/pcwformats/jno/`：`parser.py`（容错 XML）、`mapping.py`（partType→原生 def、尺寸估计、燃料类型标签）、
    `compiler.py`（XML → 原生包 + scenario + stage_plan + warnings）、`exporter.py`（未修改包受限无损往返）、
    `coverage.py`（只读语料扫描）。
  - `fixtures/jno/__new__.xml`（只读副本）、`fixtures/crafts/new.pcwcraft.json`（v2 编译原生包）、
    `scenarios/new_benchmark.scenario.json`（包内 scenario 导出）。
  - `reports/core/benchmark.{md,json}`、`engine_nozzle.md`、`flight_control.md`、`coverage.{md,json}`；
    `reports/core/verify_core_engine/verification_report.{md,json}`。
  - `tools/pcwformats/tests/`：pytest 覆盖 schema/编译/往返/CLI/coverage/benchmark。

## 2. JNO XML 结构（只读观察）与解析降级

根 `<Craft>` 属性：`name/xmlVersion/price/initialBoundsMin/Max/activeCommandPod/localCenterOfMass/...`。
主体：`<Assembly>/<Parts>/<Part id partType position rotation rootPart ...>`（`position` 米、`rotation` 度欧拉）、
`<Connections>/<Connection partA partB ...>`、`<Bodies>/<Body id partIds mass ...>`、`<Collisions>`。
`<Part>` 子节点如 `FuelTank(capacity,fuel,fuelType)`、`RocketEngine(mass,nozzleThroatSize,fuelType)`、
`Fuselage(...)`、`ScalablePod(mass)`、`Parachute`、`Eva` 等被保留；`activationStage` 用于生成原生分级计划。

解析容错（全部写入 `warnings`，不崩溃）：非法数字/向量回退、缺 `rootPart`（`missing_root_part`）、多根
（`multiple_root_parts`）、重复 id（`duplicate_part_id_ignored`）、无效/自连边、断连分量（`disconnected_component`）、
环/冗余边（`connection_cycle_or_redundant_edge`）、Body 引用缺失/重复/无归属、空 `Craft@name` 回退文件 stem。
XML 语法错误、根非 `<Craft>`、缺 `<Assembly>` 或无零件抛 `JnoParseError`/`PcwFormatError`。

## 3. v2 单位/坐标/参数来源（核心变更）

- **物理真值改变**：JNO 的 `Body.mass×100 kg`、`RocketEngine.mass`、`ScalablePod.mass`、`FuelTank capacity/fuel × 密度`
  与推力/Isp 标定**不再作为 PCW 物理真值**。质量、干重、推进剂容量、发动机推力/Isp/喷嘴参数、伞面积/Cd 全部来自
  核心原生 `PartDef` 标称值（`Query::PartCatalog`；Python 侧 `schema.OFFLINE_REFERENCE_DEFS` 为离线镜像，仅用于
  编译时估算 COM/contact、JSON 摘要与校验，运行期真值在 Rust `PartCatalog`）。
- XML 仅贡献：**拓扑/父子关系、零件位置（视觉布局）、视觉包围盒/尺寸估计、充填比例 `fill` 与 `activationStage`**。
- `fill`：由 `<FuelTank fuel/capacity>` 比例钳制到 `[0,1]` 得到（无 FuelTank 或非法为 0），写入 `craft.parts[].fill`
  与 `scenario.entities[0].parts[].fill`；核心按原生资源容量 × `fill` 初始化推进剂（仅对有质量推进剂的零件有意义）。
  `__new__` 的 fills 为 `[1,0,1,0,0]`（uid 0..4）。
- **无 per-instance overrides**：v2 编译产物 `scenario.entities[0].parts[]` 只含 `def/pos/fill/parent`，
  **不含** `dry_mass/size/resources/engine overrides`。核心 `PartPlacement.overrides` 作为旧包/测试兼容保留，
  新 JNO 桥接不再生成任何凑数覆盖；原生参数估算与来源见 `warnings.external_xml_bridge` 和 `source_meta.parameter_source`
  （`"native PCW PartDef nominal values (...)"`、`xml_mass_ignored: true`）。
- **坐标映射**：左手 Y-up JNO → PCW 机体 +Z-down：`(x,y,z)_jno → (x,z,-y)_pcw`（绕 X −90° 纯旋转，det=+1，不镜像）。
  基准 5 件按 `initialBoundsMin.y` 底端连续堆叠：发动机 z=4.270462、储罐 z=1.070462、指令舱 z=-2.129538、
  伞舱 z=-3.754538、Eva 与指令舱同中心（同 v1 位置布局）。
- **旋转**：JNO `rotation="rx,ry,rz"` 按 Unity 欧拉 `qY(ry)·qX(rx)·qZ(rz)` 转 JNO 四元数，再共轭变换
  `q_pcw=q_map·q_jno·q_map⁻¹` 得到 PCW `[w,x,y,z]`；`__new__` 全部单位四元数。核心 `PartPlacement` 仍是平移模型，
  非单位 `rot` 保留在 `craft.parts[].rot` 并警告 `part_rotation_not_simulated`。
- **地球帧自转率**：编译场景 `Earth_FRAME.rotation_rate = 0.0`（v2 修改，v1 为 0.000072921159）。原因：旧 `ground/atmosphere`
  把状态速度当作地固零速，`aero_model="full"` 扣减 `ω×r` 会在发射台制造 ~464 m/s 假相对风与 ~381 m/s² 假横载。
  全场景统一为无自转发射点简化；真实地球自转/共转帧统一列入 `12_OpenItems.md`。

## 4. 原生零件目录与 JNO 映射（v2）

核心 `Query::PartCatalog` 中 5 个原生件的 v2 标称值（完整 `property_schema` 见 `06_AIAgent_Protocol.md` 与 benchmark 报告）：

| 原生 def | 展示名 | category/role | dry_mass (kg) | size (m) | resources / engine / parachute |
|---|---|---|---:|---|---|
| `capsule_mk2` | Capsule Mk2 | command/command | 950 | 2.0×2.0×2.9 | 仅 `power` 容量 3.6e6、密度 0（无质量）；无推进剂 |
| `fuel_tank_medium` | Fuel Tank M | fuel/tank | 420 | 2.0×2.0×3.5 | `kerolox` 容量 6400 kg，密度 1.0，fill 1 |
| `engine_chem_m2` | Liquid Engine M2 | engine/engine | 560 | 1.8×1.8×2.9 | `thrust_vac=130000 N`、`isp_vac=290 s`、`kerolox`、面积比 8、腔压 4.320826 MPa、`r_exit=0.17 m`、`design_altitude_m=2800 m`、γ=1.2、最小节流 0.4、摆管 ±8°、最大速率 20°/s |
| `parachute_canister` | Parachute Canister | structure/parachute | 65 | 0.7×0.7×0.35 | 伞面积 60 m²、Cd 1.4（可展开，产生阻力） |
| `crew_member` | Crew Member | command/crew | 80 | 0.4×0.4×0.9 | `metadata.render=false`（承载质量，不渲染，无 EVA 模拟） |

JNO partType 映射（仅 `tools/pcwformats/jno/mapping.py` 允许出现 JNO 名称）：

| JNO partType 族 | 原生 def | 处理 |
|---|---|---|
| `CommandPod*` / `CommandDisc1` / `CommandChip1` / `Cockpit1` | `capsule_mk2` | 功能件；参数用原生 950 kg，不再采用 XML 质量 |
| `Fuselage1` | `fuel_tank_medium` | 功能件；参数用原生 420 kg / 6400 kg，`fill` 来自 XML fuel/capacity |
| `RocketEngine1` / `Engine1` / `Engine2` | `engine_chem_m2` | 功能件；参数用原生 560 kg / 130 kN / 290 s / 喷嘴；不再标定推力/Isp |
| `Parachute*` | `parachute_canister` | 功能件，可展开；参数用原生 65 kg / 60 m² / Cd 1.4 |
| `Eva` / `Eva-*` | `crew_member` | 被动乘员质量 80 kg、`render=false`；写 `crew_member_passive` |
| 其余 54 种（Strut/Wing/Fin/Hinge/CargoBay/NoseCone/Inlet/Label/RCS/Detacher/...） | `truss`（占位） | 被动质量+通用视觉盒，`supported=false`，带类别化原因；`unsupported_part_type`；携带燃料时告警丢弃 |

核心目录不出现任何 JNO 名称；`coverage` 的 205 文件语料显示 15 种 partType 族映射到功能件，其余 54 种为占位。

## 5. 编译管线与 Stage 计划（v2）

`compiler.compile_document(doc)`：

1. **拓扑排序**：`rootPart=true` 为根（缺失取最小 id），按 Connections BFS/小根堆生成树；断连分量各自成根；
   环/冗余边忽略并警告；按拓扑序分配 `uid`，保留 `source_ref.part_id/part_type` 与 `parent`。
2. **原生参数直取**：按 `mapping.map_part` 得到原生 def；尺寸由视觉估计；**不做 Body 干重分摊/燃料密度换算为物理质量**
   （旧 `_distribute_body_dry` 已从主管线移除，不参与产物）。`fill` 仍从 XML FuelTank 读比例，作为唯一导入控制标量。
3. **视觉布局/COM/接触半径**：基准 5 件走堆叠布局，其余走坐标映射；`bounds_min/max` 为视觉盒并集；
   `com` 用原生干重+填充推进剂质量加权（`__new__` COM z=0.855992973 m）；
   `contact_radius_m = 最低点 z − com.z`（`__new__`=4.864469027 m）；场景实体置于 `Earth` 帧
   `pos.x = R_EARTH + contact_radius`，姿态 `(w=0.70710678, x=0, y=-0.70710678, z=0)`，
   `tags.contact_radius` 与 `craft.contact_radius_m` 匹配。
4. **Stage 计划生成**：从原生 `engine_chem_m2`/`parachute_canister` 的 `activationStage` 归并：
   同级发动机→`ignite_engines`，同级伞→`deploy_parachute`；后续级有伞时先对之前已点燃发动机补 `shutdown_engines`，
   再点火本级/开伞。输出 `craft.stage_plan` 与 `scenario.entities[0].stage_plan`（**数组** `[{index,name,actions:[{type,parts,label}]}]`）。
   旧 `craft.stages`（按 activationStage 的 uid 分组清单）仍保留作编辑元数据；
   编译器不自动生成 `jettison` 动作（无分离器原生模型）。
5. **场景要素**：Earth 帧（radius 6371000 m、μ 398600441800000 m³/s²、rotation_rate=0）、
   `domains`：`atmosphere`（`aero_model="full"`, `cd=0`, `cl=0`, `sea_level_pressure_pa=101325`, `rho0=1.225`,
   `scale_height=8500`, `top=200000`, `aero_damping_coeff=0.55`）、`flight_control`（启用，地面锁定 false，
   `rcs_torque_nm {x:12000,y:12000,z:4000}`，含积分项 `integral_time_constant_s=2.0`/`integral_limit_rad_s=0.8`）、
   `ground/orbit/propulsion/structure/thermal`；`dt_core=0.05`；`commands=[]`；实体名/场景名由文件名推导。
   `__new__.xml` → 场景名 `new_benchmark`。
6. **warnings（v2 码）**：`multi_body_merged`、`part_rotation_not_simulated`、`unsupported_part_type`、
   `crew_member_passive`、`stage_plan_generated`（N 级由 activationStage 生成）、`external_xml_bridge`
   （外部 XML 只提供拓扑/位置/包围盒/fill/activationStage；质量/推进/喷口/伞参数用原生标称值）、
   `propellant_in_unsupported_part_dropped`、`stage_missing_default_0`、结构化解析警告等。
   旧的 `engine_performance_estimated`/`staging_not_simulated`/`parachute_passive` 等 v1 警告码不再用于 v2 新编译产物。
7. **确定性指纹**：`source_meta.import_fingerprint = sha256(canonical JSON of craft excluding source/source_meta/warnings)`；
   不含时间/随机字段，重复编译一致；`source_meta` 保存原 XML（行尾统一 LF、去 BOM）与 bodies/connections 摘要等只读透传。

### `__new__.xml` 质量预算（v2 编译产物，无 overrides）

| uid | 原生 def | 来源 partType | 干重 (kg) | 推进剂容量 (kg) | 当前推进剂 (kg) | 湿重 (kg) | fill | 渲染 |
|---:|---|---|---:|---:|---:|---:|---:|---|
| 0 | `capsule_mk2` | CommandPod4 | 950 | 0 | 0 | 950 | 1.0 | 是 |
| 1 | `parachute_canister` | Parachute1 | 65 | 0 | 0 | 65 | 0.0 | 是 |
| 2 | `fuel_tank_medium` | Fuselage1 | 420 | 6400 | 6400 | 6820 | 1.0 | 是 |
| 3 | `engine_chem_m2` | RocketEngine1 | 560 | 0 | 0 | 560 | 0.0 | 是 |
| 4 | `crew_member` | Eva | 80 | 0 | 0 | 80 | 0.0 | 否（render=false） |
| — | **合计** | — | **2075** | **6400** | **6400** | **8475** | — | — |

湿重约 8.475 t；海平面推力 120800.50 N；真空推力 130000 N；Isp 真空 290 s / 海平面 269.48 s；
海平面 TWR **1.4535**（用 g0=9.80665）；真空 Δv **4001.86 m/s**；满推力燃烧 140.01 s。
默认 COM z=0.855992973 m；接触半径 4.864469027 m。

## 6. v2 基准实测摘要（`reports/core/` 为权威）

- 命令：`py -m pcwformats benchmark fixtures/crafts/new.pcwcraft.json --headless target/release/pcw-headless.exe -o reports/core/benchmark.json --markdown reports/core/benchmark.md --nozzle-markdown reports/core/engine_nozzle.md`
- 30 s（600 tick，`dt_core=0.05`）实测：Stage 0 点火后 tick 6 发 `EngineIgnition(uid=3)`、tick 7 `Liftoff`；
  高度由 4.86 m 升至 **1833.30 m**（上升 1828.43 m）；末速 **108.45 m/s**；质量 8475 → **7108.08 kg**；
  推进剂 6400 → 5033.08 kg（消耗 1366.92 kg，与 mdot 45.7114 kg/s 一致）。节流归零后 1 s `thrust=0`、垂直速度 94.18 m/s。
- Stage 1：`shutdown_engines(uid3)` + `deploy_parachute(uid1)` 在 tick 625 触发，发 `EngineCutoff`/`ParachuteDeployed`/
  `StageActivated`/`StagePlanCompleted`；开伞 1 s 后垂直速度 **52.52 m/s**（< 94.18 m/s）；再次 `activate_next_stage`
  返回 `changed:false, completed:true` 且不重复发事件（幂等）；`Derived` 立即反映 `engine_active=false`、`thrust_n=0`、
  `parachutes[uid1].deployed=true`。
- 喷口状态表（满油门，指数大气；完整见 `reports/core/engine_nozzle.md`）：
  `p_e=72887.81 Pa`、`A_e=0.090792 m²`、`mdot=45.7114 kg/s`、`v_e=2699.1587 m/s`、设计高度 2800 m（该处 p_e/p_a≈1）；
  0 m: F=120800.50 N、p_e/p_a=0.7193；3 km: 123536.26 N、1.0238；10 km: 127163.19 N、2.3328；
  30 km: 129730.25 N、24.5325；50 km: 129974.35 N、257.9953；真空: 130000 N。
  `r_exit=0.17 m`（任务书建议 0.45–0.60 m 与 130 kN/290 s/TWR 1.45–1.55 物理不能同时成立，详见 `engine_nozzle.md`）。
- 30 s 基准 **47 项检查全部 PASS**（含质量/推力/TWR/Δv/喷口/Stage/伞/飞控/事件检查）；
  `reports/core/flight_control.md` 记录 5 km 转向 40 s（max_err=30° 为限幅初值，T+30s err 0.67°、T+40s 0.93°，
  max gimbal 6.12°，g_sat 7 tick、r_sat 6 tick /800 tick）与多发动机/气动 CP/阻尼/键盘目标测试。

**参数来源与假设**：
- 所有原生参数为 v2 物理自洽标称值（见 §4 与 `06_AIAgent_Protocol.md`）；不是 JNO 权威数据。
- `engine_chem_m2` 的 Pc=4320826 Pa、AR=8、γ=1.2 与 r_exit=0.17 m 是按标称 F_vac/Isp 反解的自洽组合；
  `design_altitude_m=2800 m` 是 `p_a(h)=p_e` 在 `p0=101325, H=8500` 下的反解值。
- `CraftAnalysis.twr_sea_level` 使用 `g0=9.80665`；`environment.surface_gravity_m_s2` 为 `μ/r²≈9.82025`，两者定义不同。
- 多级 `CraftAnalysis.stages[]`：无多刚体分离，推进剂/推力/Δv 归最早点火级，后续级仅显示整箭干重/零件数（见 `12_OpenItems.md`）。
- JNO 语义差异：JNO 有 3 刚体、分级分离与 EVA；PCW v2 是单刚体 vessel + stage 状态机（点火/关机/开伞），不物理分离。

## 7. 根目录工具层与校验

- `schema.py`：`OFFLINE_REFERENCE_DEFS` 同步 v2 五件参数；`validate_package` 校验 `pcw.craft/1` 字段、
  原生 def 参数一致性、`stage_plan` 数组形状（`index/name/actions[{type∈ignite_engines|shutdown_engines|deploy_parachute|jettison, parts, label}]`）、
  scenario 与 package 的 `stage_plan` 一致性、无 per-instance overrides、`warnings` 与摘要；`stage_plan_warnings` 对
  `jettison` 给出显式降级警告。
- `exporter.py`：仅对未修改的 `kind=="jno-xml"` 且带 `source_meta.raw_xml` 的包原样回写 LF 文本；修改/原生来源/无 blob/
  目标路径含 `CraftDesigns` 时拒绝。
- `benchmark.py`：`pcw.benchmark/2` 输出 30 s 基准与 checks，`--nozzle-markdown` 生成喷口状态表；
  输入来自原生包内嵌 scenario（无 overrides）。
- 覆盖度：205 / 205 XML 编译成功，失败 0；零件 13629（原生功能件 4995、占位 8634）；69 种 partType（15 功能族、54 占位）。
  完整结果见 `reports/core/coverage.{md,json}`。

## 8. 已知限制与降级（v2 显式暴露）

- **多刚体合并**：`<Bodies>` 全部合并为一个 PCW vessel（`multi_body_merged`）；不模拟级间分离/并联多体动力学。
- **分级状态机 vs 物理分离**：`stage_plan` 支持点火/关机/开伞，`jettison` 预留动作在运行时发 `StageActionSkipped`、
  `skipped_actions+1`，不删除/不分离零件或实体（`12_OpenItems.md` 给出下一轮多刚体路线）。`source_meta.bodies` 已保留分组信息。
- **降落伞/乘员**：降落伞可展开并产生质心阻力（伞面/伞绳/摆动不单独建模）；`crew_member` 为 80 kg 被动质量、`render=false`，
  无 EVA/乘员活动。
- **多发动机**：原生与核心已支持任意多台 `engine_chem_m2`（独立状态/摆角/推力/共享推进剂分摊/`Derived.engines[]`）；
  JNO 基准文件只有 1 台发动机；`CraftAnalysis` 统计全部发动机总和；`stage_plan` 可逐台/分组点火。
- **旋转/缩放/挂点不参与物理**：`rot` 保留并警告，视觉尺寸仅用于布局/估算；缩放件不模拟程序化变形。
- **占位件被动**：气动/控制/电力/热防护/武器/起落架/太阳能/分离器等映射为 `truss`，不产生相应物理；其携带推进剂丢弃并警告。
- **Earth 自转率置 0**：编译场景以 `rotation_rate=0` 运行（旧地面/气动共转语义未统一，见 `12_OpenItems.md`）。
- **场景命令为空**：编译包不写 `scenario.commands`；交互飞行通过协议发送 `send_input`/`activate_next_stage`/`set_attitude_target`。

## 9. 未来原生编辑器边界（本期不实现）

- `pcw.craft/1` 已将编辑数据与运行时场景分离：未来 VAB 在文档层增删改 `craft.parts[]`（`uid/def/pos/rot/size/stage/parent/fill`）
  并生成 `stage_plan`、`bounds/com/contact_radius` 与 `scenario.entities[0].parts`，不触碰核心/渲染细节。
- 下一步需要：挂点/连接图与局部旋转参与惯量/气动；自研 decoupler 多级分离；多推进剂种类与更完整资源流；
  原生编辑器参数化/材质/自定义网格；热/气动/姿控模型扩展；适配器退役。新外部格式只新增 `tools/pcwformats/<adapter>/`。

## 10. 工具 API、CLI 与复现

纯 Python 3.12 标准库，不依赖 Qt/UI；需 `PYTHONPATH=tools`（PowerShell：`$env:PYTHONPATH="tools"`）。

**稳定 API**（`tools/pcwformats/__init__.py`）：
- `load_craft(path)`、`compile_jno_xml(xml_path)`、`export_jno_xml(package_or_path, out_path)`、
  `validate_package(package)` / `validate(package)`、`load_package`、`write_package`、`inspect_package`、`PcwFormatError`。

**CLI 复现**：
```powershell
$env:PYTHONPATH = "tools"
py -m pcwformats compile fixtures/jno/__new__.xml -o fixtures/crafts/new.pcwcraft.json
py -m pcwformats inspect fixtures/crafts/new.pcwcraft.json
py -m pcwformats validate fixtures/crafts/new.pcwcraft.json
py -m pcwformats scenario fixtures/crafts/new.pcwcraft.json -o scenarios/new_benchmark.scenario.json
py -m pcwformats export fixtures/crafts/new.pcwcraft.json -o <临时路径>/roundtrip.xml
py -m pcwformats coverage "<JNO CraftDesigns 目录只读>" -o reports/core/coverage.json --markdown reports/core/coverage.md
py -m pcwformats benchmark fixtures/crafts/new.pcwcraft.json --headless target/release/pcw-headless.exe -o reports/core/benchmark.json --markdown reports/core/benchmark.md --nozzle-markdown reports/core/engine_nozzle.md
py -m pytest tools/pcwformats/tests -q
D:\dev\cargo\bin\cargo.exe test --workspace
target\release\pcw-headless.exe verify --out reports\core\verify_core_engine
```
- `tools/pcwformats/tests` 覆盖：schema/夹具摘要（v2 原生参数、无 overrides、stage_plan、warnings）、JNO 编译
  （确定性、几何/COM/contact、无 overrides、fills、stage_plan 生成、jettison 校验警告、坐标无镜像、旋转四元数、
  拓扑/坏输入/空名回退）、往返导出（LF 规范化、重导入等价、拒绝修改/原生/CraftDesigns）、CLI、coverage（可选 205 语料）、
  benchmark 端到端。当前 35 项全过。
- `source_meta.raw_xml` + `import_fingerprint` 是受限无损往返依据；任何原生编辑改变指纹即拒绝导出，不静默丢字段。
---

## 10. v3 变更：刚体地面、原生节点连接与 `craft-serve`（2026-12-29）

- **定位不变**：JNO XML 仍是临时导入桥接；v3 起原生 `pcw.craft/1` 增加 `attachment_nodes`、
  `connections` 与可编辑 `fill`，编译器同步输出这些字段但外部 XML 仍不主导长期架构。
- **JNO 编译器 v3**：
  - `LAUNCH_DOMAINS["ground"]` 写入 `collision_model:"rigid_body"`、`static_friction_mu:0.3`、
    `dynamic_friction_mu:0.24`、`contact_restitution:0.05`、`clamp_capture_m:0.01`（其余用核心默认）；
  - 每个非根 part 填 `parent_node/attach_node`，craft 顶层生成 `connections[]`（`type stack|interior`）；
    scenario placements 同步 `uid/parent_node/attach_node`；
  - 节点推断优先精确位置残差 ≤0.05 m + accepts + 法向相反；外部 JNO 不兼容层级（如旋转/离散挂载）
    回退最佳可用节点，仅用于桥接可编译（全部 JNO 语料 pytest 通过）。
- **原生校验（`tools/pcwformats/schema.py`）**：part `uid` 改为非负整数且唯一（不再强制等于数组下标）；
  parent 必须是非负整数、不能自引用、必须指向存在 uid、无环；stages/stage_plan 引用必须存在；若存在
  `connections` 则校验字段类型、uid 引用及所有有父件 part 均有连接条目。`validate_package` 保持
  `pcw.craft/1` 第一方格式校验。
- **CLI 复现命令**：

```powershell
$env:PYTHONPATH='D:\PCWEngine\tools'
py -m pcwformats compile fixtures\jno\__new__.xml -o fixtures\crafts\new.pcwcraft.json
py -m pcwformats scenario fixtures\crafts\new.pcwcraft.json -o scenarios\new_benchmark.scenario.json
py -m pcwformats validate fixtures\crafts\new.pcwcraft.json
py -m pcwformats inspect fixtures\crafts\new.pcwcraft.json
py -m pcwformats coverage fixtures\jno -o reports\core\coverage.json --markdown reports\core\coverage.md
py -m pcwformats benchmark fixtures\crafts\new.pcwcraft.json --headless target\release\pcw-headless.exe `
  -o reports\core\benchmark.json --markdown reports\core\benchmark.md --nozzle-markdown reports\core\engine_nozzle.md
target\release\pcw-headless.exe craft-serve --craft fixtures\crafts\new.pcwcraft.json --script script.jsonl
```

- **实测（2026-12-29）**：pytest `tools/pcwformats/tests` 35 passed（含 JNO 205 语料兼容扫描、
  fixture 编译确定性对比、schema/connection 校验）；重新编译 fixture 后基准 49/49 checks 通过，
  基准 30 s 高度 1835.42 m / 垂速 108.48 m/s，JNO→native→serve 质量一致 8475 kg。
- **已知限制**：v3 原生节点/连接取代了旧 `uid==index` 假设；旧 UI/工具若仍假设下标即 uid 需按
  `connections`/`uid` 读取；`craft-serve` 与 `move_part` 限制见 `12_OpenItems.md`。
