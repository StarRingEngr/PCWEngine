# PCWEngine UI v5 验收证据（`reports/ui_redesign/v5/`）

> 完成状态：**v5 主体完成，含文档/证据收尾和以下如实记录的已知限制。**
> 只修改了 `pcw_ui/**`、`docs/UI_DESIGN.md`、`reports/ui_redesign/v5/**`；未改 `crates/**`、`tools/**`、`fixtures/**`、`agent_docs/**`、`reports/core/**`；未 commit / push。
> 旧 v3 / v4 / v4.1 代码、测试与报告全部保留。

## 0. 结果摘要

| 项 | 结果 |
|---|---|
| 全量测试 | `185 passed, 1 warning in 37.91s`（唯一 warning 为第三方 `dash` pytest hook deprecation，非 UI/核心告警），日志 `pytest_v5.txt` |
| 运行期稳定性 | 真实桌面窗口 10 轮切页（20 次页面切换）：QML 警告 **0**、错误 **0**、Python 异常 **0**、TypeError **0**、`_swapped_times` 异常 **0**（`page_switch_warnings.json`） |
| 单窗口 | 全流程顶层图形窗口始终 **1** 个 `QQuickView`，可见顶层 Widget **0**（`single_window.json`、`real_core_orientation_v5.json`） |
| 真实核心首帧 | `pcw-headless.exe` v5：箭体竖直，`attitude` ENU `[0.70710678, 0.70710678, 0, 0]` → 渲染 `[1,0,0,0]`，倾角 `0.0°`，质心锚点误差 `0.0 px`；窗口 1，警告/异常 0 |
| 真油门 | Mock `throttle_sync.json` 与真实核心 `throttle_sync_real.json` 均 `all_ui_equal_core=true`（100%→0%→42%→100%→0%） |
| 真实核心节点锁定/自动调整 | `node_occupied` 拒绝且 revision 不变；占用端半径可改；`auto_resize=true` 只同步直接邻居 1 跳；`false` 返回 `interface_radius_mismatch` warning；拆件产生自由集合体 —— 核心端校验已落地，无 `core_enforcement_pending` |
| 撞击/爆炸 | Mock 真实窗口局部火球/烟尘/碎片/残骸截图与 11 条核心风格事件；无全屏遮罩（真实核心夹具无法产生离地再撞击，见限制） |

## 1. 运行命令

```powershell
# 全量测试
D:\app\Python312\python.exe -m pytest pcw_ui\tests -q

# Mock adapter v5 真实窗口证据（1320x800，DPR 1.25）
D:\app\Python312\python.exe pcw_ui\evidence_v5.py

# 真实核心 v5 证据（pcw-headless.exe）
D:\app\Python312\python.exe pcw_ui\real_evidence_v5.py

# 3 档分辨率布局检查
D:\app\Python312\python.exe pcw_ui\layout_check_v5.py
```

## 2. 证据清单（Mock 与真实核心分开）

### 2.1 Mock adapter v5（真实桌面窗口 + `MockCraftServeClient` / `MockFlightRuntime`，同一契约）

标注来源：`evidence_summary.json`（`label=mock_adapter_v5: ... inside a real desktop window`，`ok=true`，截图 1650×1000 设备像素=1320×800 逻辑 @1.25 DPR，Qt 消息 0 warnings / 0 errors / 0 Python exceptions）。

| 08 节要求 | 文件 | 真实结果 |
|---|---|---|
| 5 设计器布局与拖放 | `screenshots/designer_overview.png`、`drag_free_ghost.png`、`drag_snap.png`、`drag_drop_log.json` | 中央 3D 视口；左零件库 3 件齐全 + schema 属性；右分析/Stage/集合体；顶部工具栏 + 右上垃圾桶；自由悬浮 ghost/节点吸附/移动/非法取消记录在 `drag_drop_log.json` |
| 6 自由集合体 | `screenshots/free_assemblies_editor.png`、`free_assemblies_editor.json`、`free_assembly_launch.png`、`free_assembly_launch.json` | 主集合体 `[0,2]` 12159.859 kg + 自由集合体 `[1]` / `[3]` 各 11638.378 kg；发射后自由集合体独立 `GroundImpact/GroundContact`，主质量前后不变 12159.859 kg，HUD mass 12,159.9 kg |
| 7 造型手柄 | `handles_all.png`、`handle_length_lock.png`、`handle_mean_diameter.png/.json`、`handle_radius_connected.png`（内容同 `handle_length_lock.png`）、`auto_resize_trace.json` | 绿色轴向/黄色平均直径/蓝色局部半径箭头；平均直径 before 1.0/1.0/3.5 → preview 0.86/0.86/3.5 → committed 0.86/0.86/3.5；auto_resize 开：邻居 ctrl r_bottom 0.94；关：自身 0.9、邻居 0.94、`interface_radius_mismatch` delta 0.04；越界 `auto_resize_out_of_range` revision 不变；径向钳制 raw `1.0/0.7/0.3/0.05/0/-0.4` → preview `1.0/0.7/0.3/0.15/0.15/0.15`，`camera_unchanged_all=true` |
| 8 垃圾桶/删除 | `trash_delete.png/.json` | 删除 tank revision 2→3，tank 消失、engine 保留为自由集合体；主指令舱删除被拒并回弹；undo 恢复 |
| 9 schema 属性 | `properties.png`、`properties.json` | 三件套字段完整（来源 catalog.properties）、滑杆+输入+单位+只读；几何走 `set_geometry`、其他走 `set_property`，提交回读 |
| 10 星球 LOD | `planet_l0.png`、`planet_l1.png`、`planet_l2.png`、`planet_l3.png`、`planet_lod.json` | 高度/滞回：10/12/9→L0、2000/2010→L1、80000→L2、400000/390000→L3；飞船视图共享 `PlanetRenderer` 卡片在 lod 变化时重绘（v5.1 修复：`onLodChanged/onModeChanged/onPayloadChanged`） |
| 11 行星视图 | `planet_low_alt_trajectory.png`、`planet_high_alt.png`、`planet_view.json` | 低空 `low_local` 高度夸张 ×19，历史 2 点/预测 8 点，局部放大面板明确标注“非真实比例”；高空 globe，预测 79 点，apo 150,028.2 m / peri 0.0 m，标签不重叠 `labels_non_overlapping=true`；UI 不做轨道计算 |
| 12 撞击/爆炸 | `impact_fireball.png`、`impact_wreckage.png`、`impact.json` | 11 条事件（Landed/PartDestroyed/PartDamaged/Explosion/GroundImpact/GroundContact）；火球帧 T+1.24 s：`fx_alive=86`、类型 `fireball/smoke/dust/debris/spark`、场景 markers 82 条，画面为局部橙黄火球+灰烟+碎片+灰色损毁储罐/发动机；残骸帧 T+1.94 s：`destroyed_uids=[1,2]`、`fx_alive=44`；无全屏土黄遮罩；核心爆炸参考半径 105.34 m 在事件文本保留，局部视觉火球半径上限 2.6 m |
| 13 稳定性/回归 | `pytest_v5.txt`、`page_switch_warnings.json`、`single_window.json`、`layout_sizes.json`、`layout_design_*.png`、`layout_flight_*.png` | 185 passed；10 轮 0 警告/0 异常；单窗口 1；布局 1320×800 实际窗口 1320×800，1600×900/1920×1080 请求受本机显示上限钳制为 1539×844，6 张截图 `ok=true`、Qt warnings=0，无文字裁切/溢出 |
| 4 HUD | `flight_hud.png` | 底部主仪表条（时间/高度/速度/垂直速度/姿态/分级/真油门条/主质量/发动机状态）+ 默认折叠详情；事件流/飞行数据浮窗可折叠 |
| 3 真油门 | `throttle_sync.json`、`screenshots/throttle_ignite.png` | Mock 核心 `controls.throttle` 与 UI `throttleCore/throttleText` 初始 1.0、0、0.42、1.0、0 全部一致；`after_stage_activate_core` engineActive=true |

### 2.2 真实核心 v5（`target\release\pcw-headless.exe`，2026-12-30 v5 构建；真实桌面窗口）

标注来源：各 `*_real.json` / `real_core_orientation_v5.json` / `real_evidence_summary.json`，`label=real_core_v5...`。

| 08 节要求 | 文件 | 真实结果 |
|---|---|---|
| 1 真实发射首帧 | `screenshots/real_launch.png`、`real_core_orientation_v5.json`、`launch_clearance.json`（`real_core_v5` 段） | `position_frame_m=[6371003.32041319,0,0]`、`com_local_m=[0,-3.15958681,0]`；核心 `attitude` ENU `[0.70710678,0.70710678,0,0]` → 渲染 `[1,0,0,0]`；投影倾角 `0.0°`、`upright=true`、质心屏幕 `(660,400)`、锚点误差 `0.0 px`；窗口 1；Qt 0 警告/异常。`launch_site={earth_radius_m:6371000, ground_altitude_m:0, pad_top_altitude_m:0}`；`com_altitude_m≈3.3204 m`；喷管最低点 `lowest_point_altitude_m=0.0 == pad_top`（核心按台面零高度夹持），`clearance_above_pad_m=0.0`，按 `>= pad_top-0.02 m` 判定 `above_pad=true / not_below_ground=true`；`hardcoded_pad_5_used=false`；`render_pad_top_y=-3.3204` |
| 2 双环 | `rings_geometry_real.json` | `visible=true`；橙环 128 点/四象限各 32；蓝环前 65 + 后 65 = 130 点，四象限 `[37,28,30,35]` 全部非空；`orangeOk/blueOk=true`；`az=0, el=90, heading=[0,0,-1]` |
| 3 真油门 | `throttle_sync_real.json` | 真实核心 `Derived.controls.throttle`：initial 1.0→UI 100%，0→0%，0.42→42%，1.0→100%，0→0%，`all_ui_equal_core=true`；Qt 0 警告/异常 |
| 5 设计器真实字段 | `screenshots/real_design.png`、`real_design.json`、`properties.json` | 真实 `catalog.properties` 数量 ctrl 5 / tank 8 / engine 12；真实 parts 带 `node_occupancy / geometry_locks / geometry_editability`；保存 `v5_real_craft.pcwcraft.json` 后设计页三件套完整显示，分析/Stage/集合体来自核心 |
| 7 节点锁定/自动调整/长度端 | `node_lock_real.json`、`auto_resize_trace_real.json` | tank 双端占用 `geometry_locks` 全 true、`editability.height=false, extend_top/bottom=false, r_top/r_bottom/mean_diameter=true`；UI 截断高度提交被拒（`node_occupied`、revision 3 不变、warning）；占用 top 半径 0.95 提交成功 revision→4；`detach_part` engine 后 tank `bottom=free/top=occupied`、`extend_bottom=true/extend_top=false/height=true`，自由集合体 engine mass 460 kg，高度提交 4.0 成功 revision→6。`auto_resize=true` 返回 `auto_resized_uids=[0]`（ctrl r_bottom 1.0→1.15，r_top 保持 1.0，只同步一跳）；`auto_resize=false` tank r_top=1.05，ctrl r_bottom 仍 1.15，warnings 含 `interface_radius_mismatch`（相差 0.100 m）；`extend_end=bottom` 成功、`extend_end=top` 被拒 `node_occupied` revision 不变；双端占用 height 提交被拒 `node_occupied` revision 不变 |
| 13 真实窗口稳定性 | `real_core_orientation_v5.json`、`real_evidence_summary.json` | 真实设计页→保存→真实飞行首帧→真实油门回读→双环统计，窗口 1，Qt 警告/错误/Python 异常/TypeError 均 0 |

## 3. 本轮（收尾）代码改动

- `pcw_ui/v4/flight_page.py`
  - 油门显示以 `Derived.controls.throttle` 为权威回读，缺省才回退 `engines[0].throttle`。
  - 局部爆炸 FX 修复：核心 `Explosion` 缺 `position_frame_m` 时按 `uid` 从 `CraftAnalysis.parts[].position_local_m`（无则主 COM 局部原点）定位；核心爆炸参考半径（如 105 m）保留在事件文本，视觉火球半径钳制 ≤2.6 m，避免球体包围相机导致局部特效不可见。
- `pcw_ui/qml_v5/PlanetRenderer.qml`
  - 修复 Canvas 在 `lod / mode / payload` 变更时不重绘的问题（新增 Connections 处理 `onLodChanged/onModeChanged/onPayloadChanged`），并整理重复 Connections/括号；行星视图低空局部放大轨迹与飞船 LOD 卡片现随核心数据刷新。
- `pcw_ui/v4/design_page.py`
  - 右侧分析面板移除与 `stageSummaries` 重复的 Stage 文本行，避免 1320×800 下文字重叠。
- `pcw_ui/tests/test_v5_contract.py`
  - 真油门测试补真实 Shift/Ctrl/Z/X 按键路径与 `_pull_mock_state()` 断言 UI == 核心。
- `pcw_ui/evidence_v5.py`、`pcw_ui/real_evidence_v5.py`、`pcw_ui/layout_check_v5.py`
  - v5 Mock / 真实核心 / 3 分辨率真实窗口证据脚本；本轮修正 impact 证据改用 `advanceSim()`（驱动场景/HP/特效/HUD）并在爆炸后 0.20 s 抓火球帧、0.90 s 抓残骸帧；LOD 截图显式发出 `planetChanged/hudChanged`；清除临时探针图。
- `docs/UI_DESIGN.md`：新增第 13 章 UI v5（架构、设计器/拖放/手柄/属性、多集合体、飞行首帧/双环/真油门/HUD/局部爆炸、统一 PlanetRenderer+LOD、已知限制）。

## 4. 已知限制 / 未完成项（如实标注）

1. **飞船视图主场景星球背景**：共享 `PlanetRenderer` 以右下角上下文卡片形式随高度切换 L0/L1/L2/L3（地平线弧度/大气边缘/完整星球），主 3D `Scene3D` 的地面/发射台仍是发射场局部地形，高空时主视口未替换为全屏球面/太空背景；08 第 5.1 节“飞船视图高空在箭体背后看到完整星球轮廓”仅在 LOD 卡片层面达成，主视口为已知降级项。
2. **真实核心撞击/爆炸**：当前真实核心 MVP 夹具海平面 TWR≈0.73 且发射夹持，无法产生离地再撞击爆炸；`impact_fireball.png` / `impact_wreckage.png` / `impact.json` 是 **Mock 核心契约事件 + 真实桌面窗口** 结果，事件字段/HP/局部特效解析路径与真实核心一致，但未在真实核心上跑出爆炸。
3. **Mock 高空轨迹历史**：`mock_set_altitude` 会清空历史（`high_history_points=0`），预测 79 点与标签仍来自 Mock 核心；`planet_high_alt.png` 截图可见载具/发射点标签避让，Mock 预测虚线在图中较淡/未明显显示；低空局部放大轨迹清晰可见（历史 2 + 预测 8 点）。
4. **真实核心 launch clearance 口径**：核心将最低点夹在台面/地表零高度 `0.0 m == pad_top_altitude_m`（`clearance_above_pad_m=0.0`，`above_pad=true` 按 `>= pad_top-0.02 m` 判定），不是穿台/卡地下；若验收要求严格 `>0`，需核心侧调整零高度夹持口径。
5. **布局尺寸上限**：本机显示/窗口最大可用 1539×844，`layout_check_v5.py` 请求 1600×900/1920×1080 时窗口被宿主钳制为该上限（`layout_sizes.json` 记录），1320×800 为真实 1320×800；三档截图均无裁切，但 1920×1080 物理窗口未能在本机直接验证。
6. **Qt 退出清理**：DrainViewport 实验结论沿用 v4.1（Qt Quick3D 6.12 退出阶段清理队列内部警告若出现仅在进程退出阶段，运行期为 0 警告/0 异常，未通过关闭 Qt 消息处理器掩盖）；v5 真实窗口运行期证据均为 0 警告/异常。
7. **真实核心 `auto_resize_out_of_range` 精确错误码**：真实核心探针使用自身越界得到 `invalid_geometry`；`auto_resize_out_of_range` 精确错误码由 Mock 单测/证据覆盖；核心对邻件越界的错误码口径如需统一可后续对齐（不改变 UI 整笔回滚行为）。

## 5. 仍需核心/后续配合

- 若要在真实核心上验收撞击/爆炸与自由集合体下落全链路，需要核心提供一个可离地上升/坠地的 v5 夹具或场景（当前 MVP 夹具 TWR<1 且 clamp）。
- 飞船视图主场景若要实现全屏程序化星球/太空背景，需要后续在 `Scene3D` 增加星球背景层或支持透明背景合成（本轮未改核心，仅共享 PlanetRenderer 卡片达成 LOD 切换）。
- 真实核心高空行星视图预测轨迹与真实发射首帧“严格大于台面 0 m”口径可按验收要求进一步对齐核心输出。