# 01 系统架构

## 分层
1. PCWCore（Rust）：状态、物理、调度、事件、快照、录制。无渲染、无 UI。
2. PCWProtocol：版本化命令/查询/事件协议，本地 IPC + C ABI 绑定。
3. PCWRenderHost：独立进程，消费快照/事件；实时模式 + 离线电影模式。
4. PCWTools：Python 工具层，配置、分析、编排、数据转换、AI 胶水。

## 边界规则
- 核心不依赖渲染、不依赖 Python、不嵌入 CLR。
- 渲染层只读核心输出，不反向改物理状态。
- AI 通过协议操控核心，权限分级（见 06）。
- 玩法层作为 RenderHost/Tools 之上的独立模块，不进核心。

## 进程形态
- 库形态：供测试、离线批处理、嵌入。
- 进程形态：核心作为权威服务器或单机本地服务。
- 无头形态：CI/自主测试默认形态。

## 通信
- 控制面：命令、查询、配置（低频）。
- 数据面：状态快照、事件流、遥测（高频，可共享内存/批量）。
- 协议版本化，向后兼容策略写入协议文档。

## 模块划分（核心内）
- Scheduler：tick、子步、事件队列。
- StateStore：实体状态、稀疏历史、快照。
- FrameGraph：参考系树与转换。
- DomainPlugins：轨道/大气/海洋/地面/推进/热/结构。
- Builder：零件图与质量属性聚合。
- Recorder：录制、回放、确定性校验。
- CommandBus：命令、权限、审计。

## 原生载具格式与外部桥接（2026-12-28）
- 自研原生载具文档格式 `pcw.craft/1`（`.pcwcraft.json`：`craft` 清单 + 内嵌可运行 `scenario`）与 `tools/pcwformats/` 原生包工具链；面向未来 VAB/载具库/运行时，是核心、数据模型与 UI 的共同事实来源。
- 外部 SimpleRockets 2 / Juno XML 仅通过 `tools/pcwformats/jno/` 临时导入适配器转为原生包；核心 `pcw-core` 不出现任何外部类型名或专用字段，`source_ref`/`source_meta` 只作可选诊断/透传。未来自研编辑器成熟后可整体移除该适配器而不影响核心与原生格式（详见 `docs/JNO_BRIDGE.md`）。
- 核心只读增量扩展：5 个原生 `PartDef`、`PartPlacement.overrides`（通用实例级参数覆盖）、`Query::CraftAnalysis`（`craft_analysis`）与 `Derived.clearance_m`。