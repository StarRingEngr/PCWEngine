# PCWEngine 设计文档集

PCWEngine 是一个面向 Windows 的高精度航空航天模拟核心，不含玩法与渲染。
核心层由 AI 系统主导实现与测试，人工主要介入渲染/表现层与验收。

## 文档索引
- 00_Charter：目标、非目标、约束
- 01_Architecture：系统分层与模块边界
- 02_SimCore_TimeAndState：时间语义、步长调度、状态模型
- 03_ReferenceFrames：参考系与空间转换
- 04_DomainModels：各域物理模型与扩展接口
- 05_Builder_DataModel：建造/拼接数据模型
- 06_AIAgent_Protocol：AI 操控协议与权限
- 07_RenderHost：渲染宿主与电影模式
- 08_Multiplayer：多人同步
- 09_Performance_Budget：4GB 预算与 LOD
- 10_Verification：精度验收基准
- 11_Roadmap：里程碑
- 12_OpenItems：待定项

## 给 AI 执行系统的指令
1. 按 01–04 实现核心库与无头进程，按 06 暴露协议。
2. 按 10 的基准跑自主测试，产出报告。
3. 人工介入范围：07 渲染层、10 的验收签核、12 的开放项决策。
4. 任何偏离本文档的决策，记录到 12_OpenItems.md 并标注影响。