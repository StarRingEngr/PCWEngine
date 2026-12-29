# JNO 语料覆盖度报告（只读扫描）

- 源目录：`fixtures\jno`
- 文件总数：**1**；解析/编译成功：**1**；失败：**0**
- 零件总数：**5**；映射到原生功能零件：**5**；占位/通用 `truss`：**0**
- partType 种类：**5**（支持功能类 5 种，占位 0 种）

## xmlVersion 分布

| xmlVersion | 文件数 | 零件数 |
|---|---:|---:|
| 14 | 1 | 5 |

## partType 出现次数 Top 30

| partType | 文件数 | 出现次数 | 原生 def | 支持 | 说明 |
|---|---:|---:|---|---|---|
| `CommandPod4` | 1 | 1 | `capsule_mk2` | 是 | 原生功能映射 |
| `Eva` | 1 | 1 | `crew_member` | 是 | 原生功能映射 |
| `Fuselage1` | 1 | 1 | `fuel_tank_medium` | 是 | 原生功能映射 |
| `Parachute1` | 1 | 1 | `parachute_canister` | 是 | 原生功能映射 |
| `RocketEngine1` | 1 | 1 | `engine_chem_m2` | 是 | 原生功能映射 |

## 未支持/占位零件类型

（无）

## 每文件 warnings 汇总

- warning 总数（按 code 聚合）：{"crew_member_passive": 1, "external_xml_bridge": 1, "multi_body_merged": 1, "stage_plan_generated": 1}

| 文件 | 零件 | 支持 | 占位 | warnings 数 | warning codes |
|---|---:|---:|---:|---:|---|
| `__new__.xml` | 5 | 5 | 0 | 4 | crew_member_passive, external_xml_bridge, multi_body_merged, stage_plan_generated |
