# PCWEngine 核心引擎任务书 v2：真实参数、尾焰数据链、飞控与 Stage 计划

> 本文件交给「核心引擎 / 数据格式」agent。请先完整阅读本文件，再阅读仓库中的相关文档、代码、夹具和上一轮报告；实现方案、模块划分、数值标定与算法细节由你决定。
> 总体要求：**自研优先、物理诚实、面向长期演进**。不要为了当下演示写临时代码，不要靠改物理常数或伪造参数凑验收；当前困难程度不是限制。
> 你与负责 UI/视觉交互的 agent 严格解耦，各自只改自己的目录；UI 只消费本文件第 4 节定义的协议。

---

## 0. 所有权与边界

你拥有并只允许修改：

- `crates/**`（Rust 核心、协议、无头程序、测试）
- `tools/pcwformats/**`（原生载具包工具 + 外部格式适配器，纯 Python、无 Qt）
- `fixtures/crafts/**`、`fixtures/jno/**`
- `scenarios/` 下新增场景（不要改已有旧场景的语义）
- `docs/JNO_BRIDGE.md`、`06_AIAgent_Protocol.md`、`12_OpenItems.md`、`01_Architecture.md`、`05_Builder_DataModel.md`（做必要且精炼的补充）
- `reports/core/**`
- `tools/pcwformats/tests/**`

绝对不要修改：

- `pcw_ui/**`、`docs/UI_DESIGN.md`、`reports/ui_redesign/**`、`requirements.txt`
- `README.md`、`HUMAN_TEST_GUIDE.md`（整合时再由用户侧处理）
- `agent_docs/02_ui_layer.md`
- `10_Verification.md` 中既有阈值
- 用户本机的 JNO 存档目录 `C:\Users\Administrator\AppData\LocalLow\Jundroo\SimpleRockets 2\UserData\CraftDesigns`（只读）

仓库当前有 UI agent 留下的大量未提交改动，不要回退、清理或覆盖不属于你的文件。发现共享契约缺口时，以自己的实现保持向后兼容，并把决定写入 `12_OpenItems.md` 和最终汇报。

---

## 1. 当前基线：哪些已经完成，哪些必须修改

上一轮已完成且**不要推倒重来**：

- 原生载具包 `pcw.craft/1`、`tools/pcwformats`、JNO XML 适配器、`fixtures/jno/__new__.xml`、`fixtures/crafts/new.pcwcraft.json`、`scenarios/new_benchmark.scenario.json`。
- `Query::PartCatalog`、`Query::CraftAnalysis`、`Derived.clearance_m`、`fixtures` 和基准报告的基本结构。
- 5 个原生 `PartDef`：`capsule_mk2`、`parachute_canister`、`fuel_tank_medium`、`engine_chem_m2`、`crew_member`，以及旧 `capsule_mk1` / `fuel_tank_small` / `engine_chem_m`。

但当前实现存在用户已明确指出的问题，本轮必须解决：

1. 核心只取第一个发动机，无多发动机、无独立发动机运行状态；`ControlInput` 的 pitch/yaw/roll 只是固定角加速度的直接力矩，没有姿态目标、飞控计算机、摆管、RCS/反作用轮、气动归正/阻尼。
2. 没有 Stage 计划系统：`stage` 只是数据字段，按空格逐级激活、点火/关机/开伞都没有核心状态机和事件。
3. 质量、推力、Isp 的上一轮 JNO 标定是为了把 TWR 凑进 1.2–1.5 而做的估算（JNO 质量 ×100 kg、干重按权重硬分摊、把约 265 kN 级发动机压成 156 kN 等）；原生零件应采用物理自洽的真实量级参数，不能再沿用这套凑数标定。
4. 核心没有向 UI 暴露喷口出口压强、环境压强、面积比、出口半径、设计高度等尾焰所需的状态；UI 只能画固定橙锥。
5. `CraftAnalysis` 只有载具汇总，没有逐件质量、逐级分析、环境摘要；也没有供编辑器使用的属性模式。
6. 初始 JNO 基准夹具带有 per-instance 质量/推进覆盖，导致 `craft_analysis`、UI 零件列表与目录默认值三处数字不一致（列表 600/120/550/780/80 kg，实际 601.725/446.769/551.359/788.880/116.126 kg）。

环境：Python 用 `py`（`D:\app\Python312\python.exe`，3.12）；Rust 用 `D:\dev\cargo\bin\cargo.exe`；`python` 不在 PATH。优先只用现有依赖（`serde`/`serde_json` 等），Python 格式库仍只用标准库。

---

## 2. 总体原则

1. **原生格式与核心是唯一事实源**：`pcw.craft/1` 与 Rust 核心决定几何位置、质量、推力、气动、飞控、分级和遥测；UI 不计算物理、不解析 JNO XML。
2. **JNO 只是临时导入器**：JNO XML 仅提供“有哪些零件、连接/位置/尺寸、外形、充填比例、激活级”等输入；**JNO 的数值不再是物理真值**。原生 `PartDef` 的参数与核心物理决定质量与性能。未来移除适配器后一切必须自洽。
3. **物理诚实**：不为了让某个默认载具通过而改重力、放大推力或伪造 Isp。允许合理的工程近似，但必须在文档中写清模型、假设、适用范围和误差；不允许用未说明的 hack。
4. **真实参数优先于旧夹具**：默认夹具 `fixtures/crafts/new.pcwcraft.json` 必须按新原生参数重新生成；旧 JNO 标定覆盖删除。`__new__.xml` 仍是首飞测试基准，但测试的是“同拓扑、同外形、同充填”的 PCW 载具，不是 JNO 内部数字。
5. **扩展只增不改**：旧场景、旧测试与旧协议字段保持可用；新增字段一律 `serde(default)`，不删除旧字段。旧场景不启用新飞控/新分级时，行为保持原样。

---

## 3. 原生参数重置与 JNO 桥接调整

### 3.1 五个原生零件的基准参数

采用以下真实量级作为 `PartDef` 标称值（实现时可微调，但必须物理自洽并在报告中列明；UI 不写死这些数，只读核心结果）：

| def | 干重 | 推进剂 / 资源 | 发动机 | 说明 |
|---|---:|---|---|---|
| `capsule_mk2` | 950 kg | 无（或仅保留不影响总质量的内部资源） | — | 含结构、热盾、航电、姿态控制执行机构（反作用轮/RCS 力矩源）的合理干重；乘员另计 |
| `crew_member` | 80 kg | — | — | `render=false`，计入总质量 |
| `parachute_canister` | 65 kg | 无 | — | 含伞包与开伞机构；伞衣气动面积由伞舱能力定义并在运行时使用 |
| `fuel_tank_medium` | 420 kg | 推进剂容量 6,400 kg（液氧/煤油类） | — | 加注后总质量 6,820 kg；保留 `fill` 语义 |
| `engine_chem_m2` | 560 kg | — | 真空推力 130 kN、真空 Isp 290 s、推进剂 `kerolox` | 多发动机可安装在载具上；满推力质量流率 ≈ 45.7 kg/s |

基准整箭（5 件、满箱）：干重约 **2,075 kg**，湿重约 **8,475 kg**，推进剂 **6,400 kg**；海平面 TWR 约 1.45–1.55；真空理想 Δv 约 4.0 km/s；满推力燃烧约 140 s。要求核心计算结果与这些量级一致（报告里贴实际值）。

`engine_chem_m2` 还必须定义喷嘴/燃烧室物理参数（写入 `PartDef` 与目录）：

- 喷管面积比 `nozzle_area_ratio`、满油门燃烧室压强 `chamber_pressure_pa`、喷口出口半径 `nozzle_exit_radius_m`（与 UI 发动机模型喷口半径一致，约 0.45–0.60 m）、喷口设计高度 `design_altitude_m`、最小节流、节流/摆管响应时间常数、摆管最大角度与最大角速度、推进剂种类。
- 设计高度选在 **约 2–4 km**（即海平面略过膨胀、随上升过渡到欠膨胀），以产生可观察但合理的尾焰变化；出口静压由等熵喷管关系从腔压与面积比计算，不写死。
- 海平面推力必须小于真空推力（压力推力项 `(p_e − p_a)·A_e`），具体差值写入报告；不能两者混用。
- `propellant` 字段保留资源键语义，同时新增 `propellant_kind`（`kerolox` / `methalox` / `hydrolox` / 其他）供 UI 决定尾焰配色，不要求 UI 解析字符串猜推进剂。

旧 `capsule_mk1` / `fuel_tank_small` / `engine_chem_m` 保留，避免旧场景/测试回归。新默认夹具不要使用它们的旧便宜参数来替代五个原生件。

### 3.2 JNO 桥接与默认夹具

1. `tools/pcwformats` 编译 `__new__.xml` 时：
   - 继续从 XML 推导零件、拓扑、位置、视觉包围盒中心/尺寸与 `fill`；
   - 质量、干重、推力、Isp、喷嘴参数**直接取原生 `PartDef` 标称值**；
   - 删除上一轮为凑 TWR 生成的 per-instance 质量/资源/发动机 `overrides`（除非某个非标准尺寸必须覆盖视觉尺寸；不得再覆盖质量与推进参数来贴近 JNO 数值）；
   - 在 `craft.warnings` 与 `source_meta` 中说明“外部 XML 仅用于拓扑/外形/充填；质量与推进性能采用 PCW 原生估算参数”，`source` 仍标记 `jno-xml`。
2. 重新生成 `fixtures/crafts/new.pcwcraft.json`、`scenarios/new_benchmark.scenario.json`，并更新 `reports/core/**`。`__new__.xml` 仍作为首飞基准，但报告不再写“×100 kg/0.7 kg/L/为 TWR 猜推力”等标定过程，只保留：JNO 输入事实 → 原生参数 → 性能结果 → 与 JNO 游戏内数值差异的说明。
3. 生成 `craft.stage_plan`（见 4.1/4.5），默认基准的 `scenario` 启用新的 `flight_control` 飞控模型（见第 6 节）。
4. 覆盖率统计与往返导出测试继续通过；JNO 兼容仍只是外围适配器，核心代码不得出现 JNO 类型名。
5. 若发现 JNO 零件尺寸与原生 `size` 有冲突：以视觉包围盒的连续性为准调整 `size` 或由同轴贴合推导，不改变物理质量参数。

---

## 4. 共享契约 v2（UI 会按此消费，字段名固定）

以下均为**附加字段/新命令/新查询**；旧字段不删、不改语义（除非明确说明）。实现时如发现某名字确实不可行，先与 `agent_docs/02_ui_layer.md` 保持一致的方式更新本文件与 `06_AIAgent_Protocol.md`，不能单方面改名。

### 4.1 `pcw.craft/1` 增补：`stage_plan`

`craft` 新增可选 `stage_plan` 数组（**规范化的分级计划**）；旧 `craft.stages` 保留兼容，可由 `stage_plan` 派生/填充：

```json
"stage_plan": [
  {
    "index": 0,
    "name": "第一级",
    "actions": [
      {"type": "ignite_engines", "parts": [3], "label": "点火 主发动机"}
    ]
  },
  {
    "index": 1,
    "name": "第二级",
    "actions": [
      {"type": "shutdown_engines", "parts": [3], "label": "关机 主发动机"},
      {"type": "deploy_parachute", "parts": [1], "label": "展开降落伞"}
    ]
  }
]
```

- `stage_plan` 按激活顺序排列（第 0 级先激活），`index` 连续。
- `actions[].type` 本轮支持：`ignite_engines`、`shutdown_engines`、`deploy_parachute`；`parts` 为零件 `uid` 数组，必须存在且角色匹配（发动机只能用于前两种，伞舱用于 `deploy_parachute`）。
- 预留 `jettison`（级间物理分离）。本轮**不要求**实现真正的多刚体分离；若包中出现 `jettison`，验证时写入明确 warning，运行时产生 `StageActionSkipped` 事件并跳过，禁止伪造分离或静默丢失。`tools/pcwformats` 本轮默认不生成 `jettison`。
- 编译器由 JNO `activationStage` 生成 `stage_plan`：发动机按其 `activationStage` 生成 `ignite_engines`，伞舱按其 `activationStage` 生成 `deploy_parachute`；**若某一级有非发动机动作且更早级已有点火发动机，则在该级动作前自动补 `shutdown_engines`（对象为此前已点火的发动机）**。因此 `__new__.xml` 得到：第 0 级点火，第 1 级关机 + 开伞。
- 原 `stage` 字段可继续保留为每件零件的激活级信息；没有 `stage_plan` 的旧包/旧场景按旧行为运行（发动机仍由 throttle 直接驱动，无新分级状态机）。

### 4.2 `Query::CraftAnalysis` 增补

保留原有全部字段，新增：

```json
{
  "parts": [
    {"uid": 0, "def": "capsule_mk2", "dry_mass_kg": 950.0,
     "propellant_mass_kg": 0.0, "propellant_capacity_kg": 0.0, "wet_mass_kg": 950.0}
  ],
  "stages": [
    {"index": 0, "name": "第一级", "part_count": 2,
     "wet_mass_kg": 8475.0, "dry_mass_kg": 2075.0, "propellant_kg": 6400.0,
     "engine_count": 1, "thrust_sl_n": 125000.0, "thrust_vac_n": 130000.0,
     "isp_sl_s": 280.5, "isp_vac_s": 290.0, "twr_sl": 1.50,
     "burn_time_s": 140.0, "delta_v_vac_m_s": 4000.0}
  ],
  "environment": {
    "body": "Earth", "surface_gravity_m_s2": 9.80665,
    "sea_level_pressure_pa": 101325.0
  }
}
```

约定：

- 原有 `wet_mass_kg`、`dry_mass_kg`、`propellant_kg`、`propellant_capacity_kg`、`engine_count`、`total_thrust_vac_n`、`isp_vac_s`、`delta_v_vac_m_s` 保留。
- 新增 `total_thrust_sl_n`、`isp_sl_s`；**`twr_sea_level` 改为按海平面实际推力计算** `total_thrust_sl_n / (wet_mass_kg * g0)`。若旧发动机没有喷嘴参数，海平面推力等于真空推力，旧测试结果不变。
- `parts[]` 顺序与 `uid` 对应载具零件；每项质量必须与运行期 `AssemblyPart`/资源状态一致，不能再出现“目录默认值与实体不一致”的情况。
- `stages[]` 按 `stage_plan` 逐级给出推进分析。没有物理分离时，推进剂统一归到最早点火级，本级 Δv 用 `Isp_vac·g0·ln(m_start/m_end)`；无发动机/无推进剂的级 `engine_count=0`、`delta_v_vac_m_s=0`、`burn_time_s=0`。多级物理分离后的逐级质量分配留待后续，文档写明。
- `environment` 来自场景中心天体/大气/重力配置；字段缺失时用合理默认并写报告。
- 世界重力用场景配置，不假设地球。

### 4.3 `Query::PartCatalog` 增补：`property_schema`

每个零件对象新增可选 `property_schema`，供编辑器按数据生成属性分组（不要求 UI 认识每个 def）。每项字段：

```json
{
  "key": "dry_mass_kg",
  "label": "干质量",
  "group": "基础",
  "unit": "kg",
  "kind": "number",
  "value": 950.0,
  "editable": false,
  "advanced": false,
  "min": 0.0,
  "max": null,
  "step": 1.0,
  "options": []
}
```

- `group` 建议固定为：`基础`、`结构`、`推进`、`气动`、`高级`；`advanced=true` 的项默认折叠在“高级”里。
- `kind` 取 `number | integer | boolean | string | enum | resource`；`options` 用于 enum。
- 本轮全部可 `editable=false`（只读展示）；核心只需为五个原生零件提供完整模式，至少覆盖：干质量、尺寸、资源容量、推力/真空 Isp、面积比、腔压、出口半径、设计高度、推进剂种类、摆管限幅、伞衣面积/Cd（若适用）。
- 发动机目录对象同时暴露 `nozzle_exit_radius_m`（顶层可选字段，便于 UI 建喷口与尾焰一致）；旧目录字段不变。
- 未知 def 或没有 `property_schema` 的旧核心数据，UI 自行兜底；核心不能因此删旧字段。

### 4.4 `Derived` 增补：飞控、发动机尾焰、伞、分级

在现有 `Derived` JSON 上新增以下字段（旧字段保留；无对应系统时给 `null`/空数组，不能缺字段导致 UI 报错）：

```json
{
  "current_stage": -1,
  "next_stage": 0,
  "ambient_pressure_pa": 101325.0,

  "attitude_target": {
    "frame": "local_enu",
    "azimuth_deg": 0.0,
    "elevation_deg": 90.0,
    "roll_deg": 0.0,
    "quat_body_to_frame": [1.0, 0.0, 0.0, 0.0]
  },
  "attitude_error_deg": 0.0,
  "actuators": {
    "gimbal_pitch_deg": 0.0,
    "gimbal_yaw_deg": 0.0,
    "gimbal_saturated": false,
    "rcs_saturated": false
  },

  "engines": [
    {
      "uid": 3, "active": true, "throttle": 1.0,
      "thrust_n": 125000.0, "mass_flow_kg_s": 45.7,
      "chamber_pressure_pa": 3000000.0,
      "exit_pressure_pa": 72000.0,
      "ambient_pressure_pa": 101325.0,
      "area_ratio": 12.0,
      "exit_radius_m": 0.55,
      "exit_velocity_m_s": 3000.0,
      "design_altitude_m": 2800.0,
      "propellant_kind": "kerolox",
      "gimbal_pitch_deg": 0.0, "gimbal_yaw_deg": 0.0,
      "gimbal_saturated": false
    }
  ],

  "parachutes": [
    {"uid": 1, "deployed": false, "canopy_area_m2": 60.0, "drag_coefficient": 1.4}
  ]
}
```

语义：

- `current_stage`：`-1` 表示尚未激活任何级；激活后为最近执行的级 index。`next_stage`：下一待激活 index，全部完成或无计划时为 `null`。
- `attitude_target` 是当前目标姿态（由核心维护；键盘/环指令更新后它也随之变化）。`quat_body_to_frame` 为机体到当地 ENU 的四元数 `[w,x,y,z]`。
- `engines[]` 每台发动机一项，`uid` 对应零件 uid；`thrust_n` 是该发动机当前实际产生的环境推力（压力推力项已计入）；`exit_pressure_pa` 随当前腔压/节流变化；`design_altitude_m` 为标称设计高度（满油门）。
- 顶层旧字段 `thrust_n`、`mass_flow_kg_s`、`engine_active`、`thrust_to_weight` 保留，`thrust_n` 为所有发动机实际推力之和，`thrust_to_weight` 用实际推力和总重。
- `parachutes[]` 每具伞一项；`deployed` 由 stage 动作控制。
- `actuators` 与每台发动机的 gimbal 字段反映执行机构实际偏角与是否饱和（供 UI 显示）。

### 4.5 新查询、新命令、新事件

- 查询 `stage_plan`（`Query::StagePlan { entity }`，协议 `"query":"stage_plan"`，只读，无副作用）：

```json
{
  "entity": 1,
  "current_stage": -1,
  "next_stage": 0,
  "completed": false,
  "stages": [
    {"index": 0, "name": "第一级", "actions": [
      {"type": "ignite_engines", "parts": [3], "label": "点火 主发动机"}
    ]}
  ]
}
```

- 命令 `activate_next_stage`（`Command::ActivateNextStage { entity }`）：执行 `next_stage` 的全部动作，更新 `current_stage/next_stage`，并发出事件。无下一级时返回明确错误或 `StagePlanCompleted` 事件（二选一并写进 `06` 文档，建议：幂等返回当前状态 + 不重复发事件，或返回 `NoNextStage` 错误，UI 能处理即可）。
- 命令 `set_attitude_target`（`Command::SetAttitudeTarget { entity, frame?, azimuth_deg, elevation_deg, roll_deg? }`）：`frame` 缺省 `"local_enu"`；`roll_deg` 省略时保持当前目标滚转。把目标方向设为指定方位/俯仰（核心内部可对目标变化做速率/误差限制）。在飞控未启用/旧场景下返回清晰错误或忽略并说明。
- `SendInput`（现有命令不改结构）：
  - `throttle` 仍是 `0..1` 全局节流；
  - 当新飞控启用时，`pitch/yaw/roll` 是驾驶杆输入 `-1..1`：按住按固定最大角速率改变目标姿态（pitch 绕机体 +X、yaw 绕 +Y、roll 绕 +Z；正负号与 UI 约定一致并在文档写清），松开即保持当前目标，飞控自动追目标；
  - 当新飞控未启用（旧场景/旧测试）时保持旧的直接 RCS 角加速度行为。是否启用由场景/实体的飞控配置决定，旧场景默认关闭。
- 新事件常量（`event.rs::kinds`，`SimEvent.kind` 用这些字符串）：
  - `StageActivated`（data 含 `stage`, `name`, `actions`）
  - `StagePlanCompleted`
  - `ParachuteDeployed`（data 含 `uid`, `canopy_area_m2`）
  - `StageActionSkipped`（保留动作如 `jettison`）
  - 发动机仍沿用已有 `EngineIgnition` / `EngineCutoff`（多发动机时 data 带 `uid`）；`Liftoff` / `Landing` 保持；
  - 可在 `AttitudeTargetReached` 仅用于内部/调试，不强制。
- 更新 `hello.capabilities` 中相关 query/command 列表与 `06_AIAgent_Protocol.md` 示例。

### 4.6 参考系与符号约定（必须写死并测试）

- `local_enu`：原点在当前实体径向位置，轴为 Up（当地天顶）、East（东）、North（北）。
- `azimuth_deg`：从 North 顺时针，North=0°，East=90°；`elevation_deg`：从当地水平面起，向上为正，范围 `[-90, +90]`（发射台竖直向上 = `elevation_deg=90`；正东水平 = `az=90, el=0`）。
- 目标鼻锥方向在 ENU 中：`dir = (cos(el)·sin(az), cos(el)·cos(az), sin(el))`（按 E,N,U 顺序）。
- 箭体鼻锥指向机体 `-Z`（`+Z` 沿箭体向下，与现有 `pcw.craft/1`、`thrust_dir_body` 约定一致；实现时仔细核对现有 `EngineSpec` 当前默认值，不要沿用错误的 `Vec3::X` 默认）。
- 目标四元数表示机体到当地 ENU 的旋转，UI 只用回传值显示，不自行推导。
- 滚转：`roll_deg` 以什么零位定义（例如目标方向确定后、箭体径向参考与当地竖直的夹角）由你定，但必须稳定、连续、无 360° 跳变，并写入 `06` 文档。

---

## 5. 推进、喷口物理与尾焰数据链

### 5.1 多发动机运行模型

- 一个载具可以有任意多个 `engine` 零件，每个有独立 uid、独立 `active/armed`、独立节流（由全局 throttle 缩放）、独立摆角、独立推力/质量流率。删除“只取第一个 engine”的限制。
- 每个发动机从所属 `AssemblyPart` 的资源中消耗推进剂（推进剂总量与逐件资源保持一致；现有 `consume_resource` 的镜像逻辑可复用/扩展）。资源耗尽时对应发动机自动熄火并事件；不允许共享一份推进剂却重复扣减。
- 多发动机可以有不同的安装位置（从零件位置/质量中心得到力臂），总推力和总力矩为各发动机之和；`engine_mount` 的旧单发动机字段保留兼容。
- 旧场景/旧单发动机路径行为不变；`EngineSpec` 新字段全部 `serde(default)`，无喷嘴参数的旧发动机退化为原模型（海平面=真空推力，无摆管）。

### 5.2 喷口热力学与性能

对化学发动机，至少实现以下稳态/准稳态关系（参数在 `PartDef`/override 里；中间量合理即可，不需要 CFD）：

- 由满油门腔压 `pc`、面积比 `ε = Ae/At`、比热比 `γ` 和喷口出口马赫数求出口静压 `pe` 与出口温度/速度；节流时近似 `pc ∝ throttle`，`mdot ∝ pc`（可带最小节流与启动/关机时间常数）。
- 质量流率 `mdot = thrust_vac / (Isp_vac · g0)` 为标称满油门值；出口面积 `Ae = π·r_exit²`（`r_exit = nozzle_exit_radius_m`），喉部面积由面积比得到。
- 推力：真空推力 `F_vac = mdot·v_e + p_e·A_e`；环境推力 `F(pa) = mdot·v_e + (p_e − p_a)·A_e`，其中 `v_e` 为喷口出口速度（与有效排气速度区分开）。标称 `thrust_vac`、`isp_vac` 与这些量自洽，误差在可解释范围。
- 设计高度：`p_a(h_design) = p_e`（用场景大气模型反解，报告里给出）；`exit_pressure_pa` 在节流时随 `pc` 变化，`design_altitude_m` 为标称满油门值。
- 海平面推力与 Isp 由 `p_a = 场景海平面压强` 计算；`CraftAnalysis` 与实时 `Derived` 必须用同一套函数，禁止两处各写一套。
- 不要求模拟流动分离、激波精细结构等；但导出的 `exit_pressure_pa`、`ambient_pressure_pa`、`area_ratio`、`exit_radius_m`、`exit_velocity_m_s`、`design_altitude_m` 必须来自真实模型，足够 UI 区分过膨胀/设计/欠膨胀。
- 大气模型以现有 `atmosphere.rs` 为准；超出大气顶层时 `ambient_pressure_pa` 趋近 0（不要返回 `null`，UI 要算压比；给极小正常值或真实 0 并在文档说明）。`vacuum` 情况下压力推力项退化为 `p_e·A_e`。

### 5.3 静态校验

- 加一个无头单测/脚本，输出 `engine_chem_m2` 在满油门、海平面、3 km、10 km、30 km、50 km、真空下的 `pa`、`pe`、`pe/pa`、`thrust_n`、`mdot`、`design_altitude`，确认：海平面推力 < 真空推力；高度越高推力越接近真空值；设计高度附近压比≈1。
- 这些数值写进 `reports/core/benchmark.md` 或单独的 `reports/core/engine_nozzle.md`，UI 的尾焰验证会引用。

---

## 6. 飞控、姿态动力学与气动

### 6.1 新飞控模型（只对启用的场景生效）

新增配置（放在场景的 domain 配置中，名称与位置按现有配置机制决定，例如 `flight_control`），至少包含：

- 启用开关、PD 增益（或等效的自然频率/阻尼比）、最大目标角速度、姿态误差限幅/防饱和；
- TVC：每台发动机 max gimbal angle（度）、max gimbal rate（度/s）、作动器时间常数、thrust 有效范围；
- RCS/反作用轮：等效三轴力矩上限（N·m）、响应时间；
- 是否允许地面（`landed`/压在发射台）转动：默认不允许在地面旋转，起飞离地后才响应目标姿态（但允许在待发时设置目标方向）。

原生 5 件载具的 `scenario` 必须启用它；旧 `rocket_first_flight.json` 等旧场景不启用，保持旧行为与旧测试。

### 6.2 控制链

目标方向/姿态（来自 `set_attitude_target`、键盘杆量或默认当地天顶）→ 飞控：

1. **目标管理**：`SetAttitudeTarget` 设定目标 az/el（相对当地 ENU）；键盘 pitch/yaw/roll 按最大角速率推进目标 quaternion；松开后目标保持；有速率/误差限制，防止瞬间 180° 翻转导致饱和或奇异。
2. **姿态误差**：当前 `q_body_to_frame` 与目标的误差四元数（取最短弧，注意机体轴与 `-Z` 鼻锥约定）→ 误差角/误差轴（体轴系）。输出期望角加速度或期望力矩：`τ_des = Kp·e_body − Kd·ω_body`（可加前馈/陀螺项）；误差大时限制期望角速度或误差角，防积分饱和。
3. **执行机构分配**：
   - TVC：对每台点火发动机，将其推力方向在机体 pitch/yaw 平面偏转，产生力矩 `r_mount × T_dir·F`；摆角受 `max_gimbal_angle` 与 `max_gimbal_rate`、作动器时间常数限制；权限随推力变化（推力为 0 则无权限）。优先用 TVC 承担 pitch/yaw，必要时参与 roll。
   - RCS/反作用轮：承担剩余力矩，主要是 roll 与低推力时的姿态控制；有三轴饱和上限。
   - 总执行力矩可能饱和；输出 `gimbal_saturated` / `rcs_saturated` 和实际偏角。
4. **刚体转动**：`I·ω̇ + ω × (I·ω) = τ`（含陀螺耦合项），`q̇ = ½ q ⊗ ω`；`I` 随质量和推进剂分布变化更新，不能只对初始惯量张量做统一缩放（若燃料均匀消耗导致张量比例不变可证明并说明，但多件/多发动机必须按装配质量属性计算）。
5. **气动力与力矩**（现有 `atmosphere.rs` 只给质心阻力/升力，必须扩展）：
   - 用相对大气速度（扣除大气随天体自转速度）在体轴系求攻角 α、侧滑角 β、动压 q；
   - 按各件/整箭几何给出压心 CP、参考面积、法向力斜率、轴向阻力系数（`PartDef` 可带气动字段，缺省按 role/尺寸给出保守值）；在 CP 施加法向力与阻力，产生绕质心的气动力矩；
   - 当 CP 在质心之后时产生恢复（归正）力矩，在质心之前时产生失稳力矩；加入与动压和角速度相关的俯仰/偏航/滚转气动阻尼；低速/真空中气动力矩趋近 0；
   - 伞展开后额外增加阻力（见 6.4），也要合理作用于质心/连接点（本轮可只作用质心，文档说明）。
6. **可控性验收**：默认 5 件载具在满推力下，于升空后通过目标姿态指令（例如 5 km 后目标俯仰 60°、方位 90°）能稳定跟踪并持续受控，不发生不可恢复的发散/翻滚；气动失稳不能被忽略，也不能靠改物理常数掩盖。若参数导致摆管权限不足，先在合理工程范围内调整摆角上限、喷管设计高度、压心/质量分布并报告，不得关闭气动力矩。

### 6.3 键盘与 UI 的关系

- UI 不计算四元数、飞控或执行机构；它只发送 `set_attitude_target`（双环拖动）和 `SendInput`（键盘杆量、油门），并在 `Derived.attitude_target` / `attitude_error_deg` / `actuators` / `engines[].gimbal_*` 显示核心结果。
- 在待发态设置目标方向时，飞控可计算但地面约束阻止旋转；按下 Space 激活第 0 级并起飞后，飞控接管并追目标；飞控和 Stage 状态机需在同一 tick 内协调（先执行 stage 动作/发动机激活，再计算推力与飞控）。

### 6.4 降落伞

- `deploy_parachute` 把对应伞置为 deployed；`ParachuteDeployed` 事件；阻力 `F_d = 0.5·ρ·v_rel²·Cd·A_canopy` 沿相对速度反方向，作用于载具（或伞舱位置）；大气极稀薄时自然几乎无阻力。
- 伞衣面积/Cd 存入 `PartDef`（例如 60 m²、Cd 1.4，具体可调并写报告）；`Derived.parachutes` 暴露 deployed/area/Cd；UI 据此渲染伞。
- 可重开/收起本轮不需要；重置场景即恢复未展开。落地后保持 deployed 状态。
- 本轮不做真正多刚体级间分离，但伞与载具一体；若未来 jettison 分离，伞只跟随所属实体。

---

## 7. Stage 计划状态机与多发动机协同

1. 新场景/新包存在 `stage_plan` 时：所有发动机初始 `active=false`；不按 throttle 自动点火，必须由 `ignite_engines` 动作激活。
2. `ActivateNextStage`：取 `next_stage` → 顺序执行 actions：
   - `ignite_engines`：置 active=true（已激活则幂等）；当实际推力从 0 变正时发 `EngineIgnition`；
   - `shutdown_engines`：置 active=false，产生 `EngineCutoff`（若正在产生推力）；
   - `deploy_parachute`：置 deployed=true 并事件；
   - 预留 `jettison`：不执行，发 `StageActionSkipped` 并 warning；
   - 全部执行成功后 `current_stage = index`，`next_stage = index+1` 或 `null`，发 `StageActivated`；没有下一级时发 `StagePlanCompleted`。
3. `throttle` 仍是全局节流：发动机 active 且 throttle>0 才有推力；节流归零不等于关闭 active（重新给油会再产生推力）；`shutdown_engines` 才会使发动机不再响应 throttle，直到后续 `ignite_engines` 再次激活。
4. 重放/录制/确定性：新命令与事件需纳入现有录制/回放与 hash 机制；Stage 动作在 tick 顺序上确定，不依赖墙钟。
5. 兼容：无 `stage_plan` 的旧场景沿用旧逻辑（发动机由 throttle 直接驱动，无 `activate_next_stage` 状态机，调用该命令给清晰错误或 no-op+说明）。

---

## 8. 交付物

1. **核心实现**（`crates/**`）：以上全部模型、配置、协议、事件、查询、派生字段、测试；保持 `cargo test --workspace` 与 `pcw-headless verify` 通过（新增测试不得削弱旧测试）。
2. **格式与夹具**（`tools/pcwformats/**`、`fixtures/**`、`scenarios/**`）：
   - `stage_plan` 编译与校验；
   - 去除凑数覆盖，按新原生参数重新生成默认夹具/场景；
   - 更新/新增测试；
   - 保留 JNO 205 文件覆盖与往返测试。
3. **文档**：`06_AIAgent_Protocol.md`（新命令/查询/字段/事件示例、符号约定、旧场景兼容说明）、`docs/JNO_BRIDGE.md`（参数来源改变、估算标注、jettison 限制）、`12_OpenItems.md`、必要时架构/数据模型补充。
4. **报告**（`reports/core/**`）：
   - `benchmark.md/json`：新原生参数下的质量、推力、Isp、TWR、Δv、30 s 飞行；旧/新数值对照；Stage 0/1 行为实测；参数来源与假设；
   - `engine_nozzle.md`（或并入 benchmark）：海平面—真空喷口状态表；
   - `flight_control.md`（或并入）：多发动机、摆管/RCS 权限、气动 CP/阻尼、姿态跟踪试验（含目标方向改变、误差曲线、饱和统计）；
   - `coverage.md/json` 更新。
5. **可重复脚本/测试**：
   - 默认夹具 5 件、阶段 0 点火 → 离台 → 稳定上升；阶段 1 关机+开伞（可在上升后触发并验证伞阻力/下降速度变化）；
   - 多发动机测试（合成载具 >=2 台发动机，摆管力矩和推力求和正确）；
   - 姿态目标测试：设定 az/el，验证误差收敛、目标保持、键盘杆量改变目标、地面不旋转、饱和标志；
   - 气动测试：带攻角时产生恢复或失稳力矩、阻尼随动压变化、真空中趋零；
   - `CraftAnalysis` 逐件/逐级/海平面推力/环境、`property_schema`、`stage_plan` 查询、`Derived` 新字段测试；
   - 喷口物理表测试。

---

## 9. 验收清单（全部满足才算完成）

1. 五个原生零件采用物理自洽新参数；`fixtures/crafts/new.pcwcraft.json` 重新生成且不再带凑数覆盖；`CraftAnalysis` 逐件质量之和 = 总湿重/干重+推进剂，默认载具湿重约 8.5 t、海平面 TWR 约 1.4–1.6、真空 Δv 约 4 km/s；`reports/core` 数据可追溯。
2. `__new__.xml` 仍能编译、加载并通过首飞基准：第 0 级点火离台、稳定上升；第 1 级关机并开伞，产生事件与阻力效果；`pcwformats` 覆盖/往返测试仍过。
3. 多发动机可用：每台独立运行状态、推力汇总、摆管与力矩正确；`Derived.engines[]` 字段齐全且 `thrust_n` 是环境推力；喷口状态表符合第 5 节。
4. 新飞控启用时：`set_attitude_target` 生效、误差收敛、姿态保持；键盘杆量改变目标；TVC 摆角/速率/权限随推力工作，RCS/飞轮补足剩余力矩并有饱和标志；气动归正/失稳力矩与阻尼存在；默认载具可稳定受控转向；旧场景行为不变。
5. Stage 计划端到端可用：`Query::StagePlan`、`activate_next_stage`、`StageActivated/StagePlanCompleted/ParachuteDeployed/EngineIgnition/EngineCutoff` 事件正确；`current_stage/next_stage` 与 `Derived` 同步；`jettison` 不被伪造并清晰降级。
6. `CraftAnalysis` 增补字段、`PartCatalog.property_schema`、`Derived` 全部新字段通过协议测试并写入 `06`；UI 只读消费不需自行推导。
7. `cargo test --workspace`、`pcw-headless verify`、`py -m pytest tools/pcwformats/tests` 全过；旧场景/旧测试不回归。
8. 未修改 `pcw_ui/**`、`agent_docs/02_ui_layer.md`、UI 文档/报告、`requirements.txt`、JNO 原始存档目录；核心/JNO 外部名称隔离仍满足；验证阈值未改。
9. 最终汇报（见下）完整，列清模型近似、未完成项（含多刚体 `jettison` 物理分离的下一轮路线）与 UI 对接点。

---

## 10. 工作方式与最终汇报

- 自主推进，不要停在计划阶段等确认；遇到取舍按“物理诚实、向后兼容、长期可扩展、接口按本文件”决策，并记录到 `12_OpenItems.md` 与最终汇报。
- 若发现必须偏离第 4 节字段名/语义，先在 `06_AIAgent_Protocol.md` 和本文件明确写出最终契约并说明原因，保持旧字段兼容；不要默默改名。
- 完成（或阶段完成）后给用户一份精炼汇报，至少包含：
  1. 变更/新增文件清单（按目录）；
  2. 新原生参数表与默认载具质量预算、海平面/真空性能、喷口状态表摘要；
  3. 协议对接清单：`stage_plan`、新命令/查询、`CraftAnalysis`/`Derived` 新字段示例；
  4. 飞控与气动验证结果（姿态跟踪误差、摆管/饱和、受控转向测试、多发动机/开伞测试）；
  5. 测试与基准命令、结果；JNO 覆盖/往返结果；
  6. 已知限制与下一轮建议（尤其是多刚体物理分离、RCS 推进剂消耗、多级质量分配）。