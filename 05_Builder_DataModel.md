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