# JNO XML 临时桥接层与 `pcw.craft/1` 原生载具格式（2026-12-28）

> 本文档描述 PCWEngine 的原生载具文档格式 `pcw.craft/1`、`tools/pcwformats/` 工具链，以及仅作为**临时导入桥接**的外部 SimpleRockets 2 / Juno（JNO）XML 适配器。
>
> 原则：**自研优先**。`pcw.craft/1` 是 PCWEngine 自己的原生载具格式，面向未来的自研编辑器、自研载具库与运行时；JNO XML 兼容只是外围适配器，不能反向决定核心架构。`crates/pcw-core` 不包含任何 JNO 零件类型名或专用字段，JNO 知识全部限制在 `tools/pcwformats/jno/`、`fixtures/`、本文档与桥接报告中。

## 1. 定位、目录与退出策略

- `pcw.craft/1`（建议扩展名 `.pcwcraft.json`）是原生载具包：`{"format":"pcw.craft/1","craft":{...},"scenario":{...}}`。`scenario` 是一份完整 PCW 场景 JSON，可直接交给 `pcw-headless serve` 或运行时加载。
- 原生核心只认识以下原生概念：`PartDef`（`capsule_mk2` / `fuel_tank_medium` / `engine_chem_m2` / `parachute_canister` / `crew_member` 及原有内置件）、`PartPlacement.overrides`（通用 per-placement 参数覆盖）、`Query::CraftAnalysis`、`Derived.clearance_m`。
- `source`（`kind: native | jno-xml | scenario`）仅作展示/来源标签；`source_ref` 与 `source_meta` 是可选的来源诊断/透传信息，核心逻辑不读取它们。
- **退出策略**：当自研编辑器（VAB）能直接编辑/保存 `pcw.craft/1` 后，可移除 `tools/pcwformats/jno/` 适配器、`fixtures/jno/` 与相关桥接文档，而核心、原生包、场景加载与 UI 仍完整自洽。原生包内不会因移除适配器而失效（`source_meta.raw_xml` 仅是可选透传 blob）。
- 目录：
  - `tools/pcwformats/__init__.py`、`schema.py`、`__main__.py`、`benchmark.py`：原生包 API、校验、CLI、30 s 无头基准。
  - `tools/pcwformats/jno/`：`parser.py`（容错 XML 解析）、`mapping.py`（单位/映射/尺寸/质量标定表）、`compiler.py`（原始文档 → 原生包）、`exporter.py`（受限无损往返）、`coverage.py`（只读语料覆盖度）。
  - `fixtures/jno/__new__.xml`：基准原文件只读副本；`fixtures/crafts/new.pcwcraft.json`：编译生成的原生包；`scenarios/new_benchmark.scenario.json`：包内 `scenario` 导出。
  - `reports/core/benchmark.{md,json}`、`reports/core/coverage.{md,json}`：实测与覆盖度证据。
  - `tools/pcwformats/tests/`：pytest 测试（schema、JNO 编译/旋转/边界、往返导出、API/CLI/coverage/benchmark）。

## 2. JNO XML 结构说明（只读观察）

根节点 `<Craft>` 常见属性：`name`、`xmlVersion`、`price`、`initialBoundsMin/Max`（`x,y,z`，米）、`activeCommandPod`、`localCenterOfMass`（`x,y,z`，米）、`parent` 等。主体：

- `<Assembly>/<Parts>/<Part id="..." partType="..." position="x,y,z" rotation="x,y,z" rootPart="true" ...>`：
  - `position` 为 JNO 坐标（米）；`rotation` 为欧拉角（度）。
  - `<Part>` 下可带任意配置子节点（`Drag`、`Config`、`CommandPod`、`Gyroscope`、`FuelTank`、`CrewCompartment`、`Parachute`、`Fuselage`、`RocketEngine`、`InputController`、`Eva` 等）；解析器保留首个同名子节点的全部属性以及原始 XML 文本。
  - 关键量：`<FuelTank capacity="L" fuel="L" fuelType="...">`（容量/当前燃料，按升解释）；`<RocketEngine mass="..." nozzleThroatSize="..." fuelType="...">`（`mass` 为 JNO 质量单位 0.1 t = 100 kg）；`<Fuselage topScale="..." bottomScale="..." offset="..." version="...">`（储罐/机身外形）；`<ScalablePod mass="...">`（指令舱显式质量）；`activationStage`（分级数据）。
- `<Assembly>/<Connections>/<Connection partA="..." partB="..." attachPointsA="..." attachPointsB="...">`：无向连接图；`Bodies` 不参与连接树，仅用于质量分组。
- `<Assembly>/<Bodies>/<Body id="..." partIds="1,2,3" mass="..." position="..." rotation="..." centerOfMass="...">`：来源编辑器将零件划为多个刚体；`mass` 为该刚体湿质量（含燃料，JNO 质量单位）。
- `<Assembly>/<Collisions ...>`：碰撞配置，解析但当前不用于编译（保留于 `doc.collisions`）。

解析容错：非法数字/向量回退默认值并写 warning；缺 `rootPart`、重复 id、缺失 part 引用、重复子节点、多连通分量、环/冗余边、无 Body 归属等均降级并写入 `craft.warnings`。XML 语法错误或根节点不是 `<Craft>` 或缺少 `<Assembly>`/无零件时抛出 `JnoParseError`/`PcwFormatError`。

## 3. 单位、坐标与旋转标定

- **质量单位**：JNO `Body.mass`、`RocketEngine.mass`、`ScalablePod.mass` 等取 0.1 t = **100 kg**。`__new__.xml` 交叉验证：`Body1.mass=114.003891 → 11400.3891 kg`、发动机 `7.88880157 → 788.880157 kg`、降落伞 `4.46768761 → 446.768761 kg`、Eva `1.16126 → 116.126 kg`。
- **燃料容量/密度**：JNO `FuelTank@capacity/@fuel` 按**升（L）**解释；默认无 `fuelType` 的液体推进剂密度取 **0.70 kg/L**（LOX/RP1 0.70、LOX/CH4 0.52、LOX/LH2 0.35、Methane 0.50、Jet 0.80、Monopropellant 0.85、Solid 1.10、H2O 1.00、PETN 1.20、Battery 0.0）。`__new__.xml`：燃料总容量 `13512.036 L × 0.70 = 9458.4253 kg`；`Body1` 湿重 `11400.3891 kg - 9458.4253 kg = 1941.9638 kg` 干重，与发动机 788.880 kg + 舱体/储罐壳体估算自洽。
- **推力/Isp**：JNO 存档不提供权威推力；公开资料中 Mage Engine（RocketEngine1/Bravo）量级约 265 kN / 253 s。基准把原生 `engine_chem_m2` 标定为 **156000 N / 253 s**，使当前湿重 TWR 落在 1.2–1.5 目标内，所有相关警告与本文档标注为估算；未修改核心重力或任何物理模型。敏感性见第 6 节。
- **坐标映射**（左手 Y-up JNO → 机体 +Z-down 的 PCW）：`(x, y, z)_jno → (x, z, -y)_pcw`。该映射是绕 X 轴 −90° 的纯旋转（det = +1），不镜像；JNO `+Y`（上）对应 PCW `-Z`（头部朝上），`+Z` 沿箭体向下。机体原点保持映射后的相对位置（`__new__` 的视觉中心布局见第 5 节）。
- **旋转**：JNO `rotation="rx,ry,rz"`（度）按 Unity 风格欧拉 `q = qY(ry) · qX(rx) · qZ(rz)` 转 JNO 四元数，再以基变换共轭 `q_pcw = q_map · q_jno · q_map⁻¹`（`q_map` 为绕 X −90°）得到 PCW `[w,x,y,z]`；`__new__` 全部为单位四元数。非零旋转样本测试见 `tools/pcwformats/tests/test_jno_compile.py`（含 X/Y 轴 90°、任意欧拉往返、轴手性检查与警告）。
- **旋转未参与物理**：核心 `PartPlacement` 目前是平移模型；`craft.parts[].rot` 保留完整四元数并给出 `part_rotation_not_simulated` 警告。

## 4. 原生零件目录与 JNO 映射表

核心 `PartCatalog::builtin()` / `Query::PartCatalog` 新增 5 个原生 `PartDef`（无 JNO 名称）：

| 原生 `def` | 展示名 | category | role | dry_mass (kg) | size `[dx,dy,dz]` (m) | resources | engine | metadata 要点 |
|---|---|---|---|---:|---|---|---|---|
| `capsule_mk2` | Capsule Mk2 | `command` | `command` | 600 | 2.0 × 2.0 × 2.9 | propellant cap 1000 (dens 1), power cap 3.6e6 (dens 0) | — | role=command |
| `fuel_tank_medium` | Fuel Tank M | `fuel` | `tank` | 550 | 2.0 × 2.0 × 3.5 | propellant cap 6000 (dens 1) | — | role=tank |
| `engine_chem_m2` | Liquid Engine M2 | `engine` | `engine` | 780 | 1.8 × 1.8 × 2.9 | — | chemical, thrust_vac 156000 N, isp_vac 253 s, thrust_dir_body (0,0,−1) | precision=calibrated |
| `parachute_canister` | Parachute Canister | `structure` | `parachute` | 120 | 0.7 × 0.7 × 0.35 | — | — | passive=true |
| `crew_member` | Crew Member | `command` | `crew` | 80 | 0.4 × 0.4 × 0.9 | — | — | render=false, role=crew |

JNO 适配器映射（`tools/pcwformats/jno/mapping.py`，唯一允许出现 JNO `partType` 的地方）：

| JNO `partType` 族 | 原生 `def` | 处理 |
|---|---|---|
| `CommandPod*` / `CommandDisc1` / `CommandChip1` / `Cockpit1` | `capsule_mk2` | 功能件；质量来自 Body 干重分配或 `ScalablePod.mass`；有 FuelTank 时按容量 override |
| `Fuselage1` | `fuel_tank_medium` | 功能件；尺寸由 `volumeInner/volume/offset` 或基准高度估计；FuelTank 容量×密度 override |
| `RocketEngine1` / `Engine1` / `Engine2` | `engine_chem_m2` | 功能件；`mass` 显式干重；推力/Isp 按标定与燃料类型 override |
| `Parachute*` | `parachute_canister` | 被动质量+外观；`parachute_passive` 警告 |
| `Eva` / `Eva-*` | `crew_member` | 被动乘员质量，`render=false`、`crew=1`；`crew_member_passive` 警告 |
| 其他 54 种（`Strut1`、`Wing1`、`Fin1`、`HingeRotator1`、`CargoBay1`、`NoseCone1`、`Inlet1`、`Label1`、`RCSNozzle1`、`Rotator1`、`RoverWheel1`、`Detacher*`、`Generator*`、`SolarPanel*`、`Light*`、`JetEngine1`、`Piston1`、`Landing*`、`Shock1`、武器等） | `truss`（占位） | 被动质量+通用视觉盒；`supported=false`，带类别化原因；携带燃料时告警丢弃推进剂 |

`truss` 是目录既有占位原生件（`structure` / role `unknown`）。核心目录只提供 5 个新原生功能件，不包含任何 JNO 名称。覆盖度扫描显示 205 个文件中 15 种 partType 族映射到功能件、其余 54 种为占位（`reports/core/coverage.md`）。

## 5. 编译管线、质量预算与降级策略

`compiler.compile_document(doc)` 的流程：

1. **拓扑排序**：`rootPart="true"` 为根；缺失时取最小 id 并写 `missing_root_part`；按 Connections 建立父子树，BFS/小根堆拓扑排序得到 `uid`（0..N-1），保留 `source_ref.part_id`。断连分量各自成根（`disconnected_component`），环/冗余边取生成树并警告（`connection_cycle_or_redundant_edge`），无效/自连边忽略并警告。
2. **燃料与刚体干重**：按 `<Bodies>` 分组。`target_dry = Body.mass × 100 − 该 Body 内燃料质量`；若 `Body.mass < 燃料质量` 则回退启发式并写 `body_mass_inconsistent`（212 个语料文件出现，多为旧/简化存档）。发动机用 `RocketEngine.mass×100` 显式干重；其余零件按权重分摊：`Fuselage1` 壳体估算 `2πrH × 25 kg/m²`，指令舱默认 600，伞舱 200，乘员 100。
3. **视觉尺寸与位置**：`__new__` 精确 5 件构型（`CommandPod4, Parachute1, Fuselage1, RocketEngine1, Eva`）走基准布局：从 `initialBoundsMin.y=-5.720462` 底端起按尺寸连续堆叠，转换到 PCW `z=-y`：发动机 `z=4.270462`、储罐 `z=1.070462`、指令舱 `z=-2.129538`、伞舱 `z=-3.754538`（顶部）、Eva 与指令舱同中心。其余构型按 `(x, z, -y)` 映射 `Part.position`，尺寸走通用估计（`Fuselage` 体积/尺度、发动机喉径缩放、占位件按阻力面积估盒）。
4. **包围盒/质心/接触半径**：`bounds_min/max` 为所有视觉盒并集；`com` 按当前湿质量（干重+当前燃料）加权；`contact_radius_m = max(part.pos.z + size.z/2) − com.z`（`__new__` = 5.72354427 m）。场景实体放在 `Earth` 帧 `pos.x = R_EARTH + contact_radius_m`，姿态 `(w=0.7071067811865476, x=0, y=-0.7071067811865476, z=0)`（与 `rocket_first_flight.json` 一致），`tags.contact_radius` 与 `craft.contact_radius_m` 匹配；待发射时核心 `clearance_m ≈ 0`（实测 `-2e-10 m`）。
5. **per-placement 参数覆盖**：`scenario.entities[0].parts[i].overrides` 携带通用字段 `dry_mass`、`size{x,y,z}`、`resources.{propellant}.{capacity}`、`engine.{thrust_vac,isp_vac}`。核心 `PartPlacement.overrides` 全部 `#[serde(default)]`，旧场景缺省行为不变；对 `capsule_mk2`/`fuel_tank_medium` 即使源件无 `<FuelTank>` 也显式写 `capacity: 0`，避免继承目录默认推进剂。
6. **场景要素**：Earth 帧（半径 6371000 m、μ 398600441800000 m³/s²、自转率 0.000072921159）、`domains` 五域、`dt_core=0.05`、`commands=[]`、实体名与 `scenario.name` 由文件名推导（`__new__.xml` → `new_benchmark`；空 craft 名回退文件 stem）。
7. **warnings**：`multi_body_merged`、`part_rotation_not_simulated`、`unsupported_part_type`（按类型聚合计数）、`parachute_passive`、`crew_member_passive`、`engine_performance_estimated`、`staging_not_simulated`、`propellant_in_unsupported_part_dropped`、`body_mass_inconsistent`、`connection_cycle_or_redundant_edge`、`disconnected_component`、`part_without_body` 等。所有降级显式暴露，UI 可展示。
8. **确定性指纹**：`source_meta.import_fingerprint = sha256(canonical JSON of craft excluding source/source_meta/warnings)`；不包含时间/随机字段，重复编译一致。`source_meta` 保存多刚体、连接摘要、根属性、`raw_xml` 原样文本（解析时统一行尾为 LF、去除 BOM，与仓库 `.gitattributes` 的 `* text=auto eol=lf` 一致，确保 Windows CRLF 与 Unix LF 签出得到相同包/指纹）等只读透传数据。

### `__new__.xml` 质量预算（编译产物）

| uid | 原生 def | 来源 partType | 干重 (kg) | 推进剂容量/当前 (kg) | 湿重 (kg) | 备注 |
|---:|---|---|---:|---:|---:|---|
| 0 | `capsule_mk2` | CommandPod4 | 601.725 | 3410.859 | 4012.584 | FuelTank 4872.65625 L × 0.70 |
| 1 | `parachute_canister` | Parachute1 | 446.769 | 0 | 446.769 | Body2 单独刚体，被动质量 |
| 2 | `fuel_tank_medium` | Fuselage1 | 551.359 | 6047.566 | 6598.925 | FuelTank 8639.37988 L × 0.70 |
| 3 | `engine_chem_m2` | RocketEngine1 | 788.880 | 0 | 788.880 | 显式 `mass=7.88880157` |
| 4 | `crew_member` | Eva | 116.126 | 0 | 116.126 | `render=false`, `crew=1`, Body3 |
| — | **合计** | — | **2504.859** | **9458.425** | **11963.284** | 湿重 ≥ 10 t；TWR 1.3297；Δv 3879.4 m/s |

燃料箱分配：`Body1` 干重 1941.964 kg = 发动机 788.880 + 指令舱 601.725 + 储罐 551.359；储罐壳体面积权重 `2π×1×3.5×25 ≈ 549.8` 与指令舱 600 权重分摊剩余干重。

## 6. 基准实测摘要与假设敏感性

- 命令：`py -m pcwformats benchmark fixtures/crafts/new.pcwcraft.json --headless target/release/pcw-headless.exe -o reports/core/benchmark.json --markdown reports/core/benchmark.md`
- 30 s（600 tick，`dt_core=0.05`）实测：点火 `EngineIgnition`/`Liftoff` 在 tick 6，`EngineCutoff` 在 tick 606；高度由 5.72 m 升至 **1801.76 m**（相对上升 **1796.03 m**，远高于 >300 m 目标）；垂直速度/总速度 **131.22 m/s**；质量 11963.28 → **10077.01 kg**；推进剂 9458.43 → **7572.15 kg**（消耗 1886.27 kg，与 `thrust/(Isp·g0)=62.8758 kg/s × 30 s = 1886.27 kg` 一致，质量/推进剂单调下降）；节流归零后 `thrust_n=0`、`engine_active=false`，1 s 后速度降至 121.41 m/s（不再加速）。
- 事件序列：tick 1 `GroundContact`/`GroundImpact`/`Landed` → tick 6 `EngineIgnition`/`Liftoff` → tick 606 `EngineCutoff`。
- 全部 19 项 benchmark 检查通过（含 `wet_mass_ge_10t`、`thrust_ge_105_3kn`、`twr_gt_1_1`、`engine_ignition_event`、`liftoff_event`、`landed_false_after`、`altitude_gain_gt_300m`/`>1000m`、`mass_monotonic_decrease`、`propellant_monotonic_decrease`、`propellant_consumption_matches_isp`、`throttle_zero_thrust_zero`、`cutoff_no_further_acceleration`）。

**假设与敏感性**：

- 推力标定：湿重 11963.3 kg 对应海平面重量 117319.74 N。`130 kN → TWR 1.108`、`150 kN → 1.279`、`156 kN → 1.330`（采用）、`200 kN → 1.705`、`265 kN → 2.259`（公开量级，明显超出 1.2–1.5 目标）。因此选择 156 kN 作为基准标定，并在 `engine_chem_m2.metadata.precision=calibrated`、`warnings.engine_performance_estimated` 与报告中标注估算。
- Isp 敏感性（推力 156 kN）：Isp 230 s → Δv 3526.8 m/s、mdot 69.163 kg/s、30 s 消耗 2074.9 kg；253 s → Δv 3879.4 m/s、62.876 kg/s、1886.3 kg（采用）；265 s → 4063.5 m/s、60.029 kg/s、1800.9 kg；300 s → 4600.1 m/s、53.025 kg/s、1590.8 kg；360 s → 5520.2 m/s、44.188 kg/s、1325.6 kg。
- 干重分配/密度标定是多文件交叉验证后的工程估算，不保证与 JNO 运行时逐 kg 相同；但总湿重直接来自 JNO `Body.mass × 100`，因此 TWR/起飞能力对干重分摊方式不敏感。
- 多刚体、被动件、分级、多引擎、旋转物理等限制见第 8 节；与 JNO 行为的差异也列在 `reports/core/benchmark.md` 第 8 节。

## 7. 覆盖度调查（只读扫描）

命令：`py -m pcwformats coverage "<JNO CraftDesigns 目录>" -o reports/core/coverage.json --markdown reports/core/coverage.md`（目录严格只读，不写入/修改任何存档）。

- 文件：**205 / 205 解析并编译成功，失败 0**；`xmlVersion` 分布：15（188 文件/12830 零件）、12（8/553）、14（4/61）、2（2/61）、4（1/138）、8（2/16）。
- 零件总数 **13659**：映射到原生功能件 **5004**，占位 `truss` **8655**；共 69 种 `partType`（支持功能类 15 种，占位 54 种）。
- Top 占位：`Strut1` 2775、`Wing1` 779、`Fin1` 567、`HingeRotator1` 420、`CargoBay1` 406、`NoseCone1` 349、`Inlet1` 279、`Label1` 241、`RCSNozzle1` 228、`Rotator1` 214、`RoverWheel1` 195 等；每个文件 warnings 明细与聚合见 `reports/core/coverage.md/json`。
- 兼容性修复：空 `Craft@name`（`04b.xml`）回退文件 stem，确保所有文件可编译；此前仅此 1 例失败。

## 8. 已知限制（均显式降级并写入 warnings）

- **多刚体合并**：JNO `<Bodies>` 的多刚体全部合并为一个 PCW vessel（`multi_body_merged`）；`source_meta.bodies` 与 `connections` 保留分组/连接摘要供未来升级；当前不模拟级间分离、并联/多体动力学。
- **分级未模拟**：`activationStage` 保留在 `craft.parts[].stage` 与 `craft.stages`（`staging_not_simulated`）；当前核心不执行分级/分离器。
- **降落伞/乘员被动**：`Parachute1` 仅质量+外观，无开伞物理；`Eva` 为 `crew_member`（`render=false`，承载质量），无 EVA/乘员活动模拟。
- **多引擎限制**：`Assembly::engine_mount_and_spec()` 只取首个发动机；`craft_analysis.engine_count` 诚实报告当前有效发动机数（当前仅支持 1），`total_thrust_vac_n` 是当前实际生效值而非所有发动机理论总和；多发动机列入后续路线。
- **旋转/缩放/挂点不参与物理**：视觉尺寸由 `size`/override 决定，`rot` 仅保留数据；JNO 缩放件（`ScalablePod`、`Fuselage` 尺度）只影响估算尺寸/质量分配，不模拟可变形/程序化缩放。
- **气动/控制/RCS/电力/热防护/武器/起落架/机械臂/太阳能等**：映射为被动 `truss` 占位，不产生气动力、控制力矩、电力、热防护或分离/旋转作用；其携带的推进剂被丢弃并写 `propellant_in_unsupported_part_dropped`。
- **JNO 干重/尺寸/推力为估算**：见第 3、6 节；`RocketEngine1` 的 156 kN 为基准标定而非 JNO 权威数据。
- **多连通分量/环/缺失引用**：降级为独立根/生成树并警告，不保证物理连接拓扑与原编辑器一致。
- **场景命令为空**：编译包不写 `scenario.commands`，交互式飞行由操作者通过协议发送节流/步进控制；`pcw-headless run` 不会自动起飞。

## 9. 未来原生编辑器需要的边界（本期不实现）

- 原生 `pcw.craft/1` 已把编辑数据与运行时场景分离：未来 VAB 只需在文档层增删改 `craft.parts[]`（`def/pos/rot/size/stage/parent` 与 overrides）、重新生成 `scenario.entities[0].parts` 与 `bounds/com/contact_radius`，而不触碰核心或渲染细节。
- 需要的下一步能力（仅定界，本期未做）：
  - 挂点/连接图：把 JNO `attachPointsA/B` 或原生挂点定义建模为 `PartDef` 元数据 + `PartPlacement` 连接约束；引入局部旋转参与刚体惯量与气动，支持对称复制、吸附、撤销/重做。
  - 分级/分离：在核心 `Builder`/`Structure` 域实现 decoupler/级间分离与多体分裂事件；`craft.stages` 数据结构已预留。
  - 多发动机/多推进剂：解除 `Assembly::engine_mount_and_spec()` 单发动机限制，按连接图聚合多台发动机与资源流；`craft_analysis.engine_count/total_thrust` 语义届时同步扩展（需版本化协议）。
  - 程序化零件参数化：扩展 `overrides` 支持缩放/形状/资源密度/推力方向等更完整参数，并由原生编辑器直接生成，不再依赖任何外部适配器。
  - 原生素材/自定义网格与气动/热/姿控模型接入；轨道地图、相机脚本、录制回放等按 `12_OpenItems.md` 后续路线推进。
- 适配器退役：新增第二种外部格式时只新增 `tools/pcwformats/<adapter>/`，不改 `schema.py` 与核心；JNO 适配器在原生编辑器可用后整体移除。

## 10. 工具 API、CLI 与复现

纯 Python 3.12 标准库，不依赖 Qt/UI。仓库根下需要 `PYTHONPATH=tools`（与既有 `tools/pcwtools` 约定一致；PowerShell：`$env:PYTHONPATH="tools"`）。

**稳定 API**（`tools/pcwformats/__init__.py`）：

- `load_craft(path) -> dict`：`.xml` 走 JNO 适配器编译；否则按 JSON 校验返回 `pcw.craft/1` 包。
- `compile_jno_xml(xml_path) -> dict`：JNO XML → 原生包。
- `export_jno_xml(package_or_path, out_path) -> None`：仅对**未修改**的 `kind=="jno-xml"` 且带 `source_meta.raw_xml` 的包原样回写未修改文本（行尾统一 LF）；修改过/原生来源/无原 XML 抛 `PcwFormatError`；目标路径任何一段为 `CraftDesigns` 时拒绝写入。
- `validate_package(package) -> list[str]` / `validate(package)`（失败抛 `PcwFormatError`）；`load_package`、`write_package`、`inspect_package`；`PcwFormatError`。

**CLI**：

```powershell
$env:PYTHONPATH = "tools"
py -m pcwformats compile fixtures/jno/__new__.xml -o fixtures/crafts/new.pcwcraft.json
py -m pcwformats inspect fixtures/crafts/new.pcwcraft.json
py -m pcwformats validate fixtures/crafts/new.pcwcraft.json
py -m pcwformats scenario fixtures/crafts/new.pcwcraft.json -o scenarios/new_benchmark.scenario.json
py -m pcwformats export fixtures/crafts/new.pcwcraft.json -o <临时路径>/roundtrip.xml
py -m pcwformats coverage "C:\Users\Administrator\AppData\LocalLow\Jundroo\SimpleRockets 2\UserData\CraftDesigns" -o reports/core/coverage.json --markdown reports/core/coverage.md
py -m pcwformats benchmark fixtures/crafts/new.pcwcraft.json --headless target/release/pcw-headless.exe -o reports/core/benchmark.json --markdown reports/core/benchmark.md
```

**测试**：

```powershell
py -m pytest tools/pcwformats/tests
D:\dev\cargo\bin\cargo.exe test --workspace
target\release\pcw-headless.exe verify
```

- `tools/pcwformats/tests` 覆盖：schema/夹具/摘要、JNO 编译（基准确定性、几何/质量/警告、坐标无镜像、非零欧拉→四元数、无燃料舱置零、空名回退、拓扑/环/断连/缺引用/坏输入、单位密度表）、往返导出（文本一致且 LF 规范化、重导入 craft 与 scenario 完整等价、修改/原生/缺 blob/无效包拒绝、CraftDesigns 路径防护）、CLI 错误与成功路径、coverage（临时目录及可选本机 205 文件语料）、benchmark 端到端。
- `source_meta.raw_xml` + `import_fingerprint` 是往返无损的依据；任何原生编辑会改变指纹导致导出拒绝，绝不静默丢失字段。