# 执行指令：工程 A UI 返修

基于当前工作区未提交的工程 A 改动，只修复下列 UI/交互问题；不开始工程 B/C，不改核心物理语义，不提交、不推送 git。

## 1. 飞行页左侧悬浮窗拖动一次后失效（阻塞）
- 根因已定位：`FlightPage.qml` 的 `panelId` 是 `v5_*`，但 `flight_v4_panel_defaults()`/`LayoutStore` 的键是 `telemetry/data/hp/stage/events`。未知 id 使 `setPanel()` 被忽略、`bringToFront()` 返回 0，`FloatingPanel` 按下时 `zOrder` 被设成 1，低于全屏 `viewMouse` 的 `z: 2`，所以第二次按下被视图层截走。
- 修复：统一 v5 浮窗 id 与布局默认键（含 `v5_freeAsm`、`v5_planet`）；保证每个浮窗的 `setPanel`/`bringToFront` 都生效；未知 id 不得返回 0 或降低层级；浮窗必须始终高于场景/`viewMouse`，置顶要能跨面板切换并持久化。
- 验收：真实窗口中对同一浮窗标题栏连续拖动 3 次，位置每次连续变化；拖 A 再拖 B 再拖 A 正常；关闭重开位置恢复；补真实窗口证据和回归测试。

## 2. 设计页拖动预览时左侧属性数值不更新（阻塞）
- 根因已定位：拖动预览只刷新 3D/叠加层，左侧 `_g_inspector_groups` 仍返回缓存的 `_inspector_groups`，右侧分析已按预览更新，导致左右矛盾。
- 修复：预览期间用 `_preview_parts` 实时重建属性面板字段（高度、上下半径、平均直径、推进剂容量/质量等），与 3D 手柄和右侧分析同步；松手提交后与核心最终值一致。拖动中不得回跳或抢输入焦点。
- 验收：拖动手柄每一步左侧数值实时变化，截图/测试覆盖。

## 3. 同批修掉已定位的交互缺陷
- `_handle_event()` 后补 `stateChanged`，让事件流和分级文字即时刷新。
- 轨道拖动/滚轮缩放/复位相机后重算损伤叠加层 HP 标签；悬停只做轻量高亮，不重建整个零件场景。
- 零件详情面板拦截鼠标点击，禁止穿透到 `viewMouse`。
- 修复 `attitude_gizmo.drag_blue()` 残留 ±90° 限制及退化回退，保证蓝环 360° 连续。
- 损伤叠加层不要整体高饱和涂绿，改为轻量轮廓/着色并处理标签重叠。
- 清理本工程相关未使用导入/dead-code warning。

完成后汇报：修改文件、测试结果（含 `pytest pcw_ui/tests` 与相关 cargo 测试）、真实窗口证据位置、未完成项。
