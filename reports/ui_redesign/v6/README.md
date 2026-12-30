# UI v6 交互修复证据

范围：只修 UI 交互与测试/测试载具，不改核心物理、不伪造核心状态。

## 本轮修复

- **设计器造型手柄简化**：移除旧 360° 环/高度旧手柄的生成与命中；只保留 2 个绿色长度箭头（连接端锁定灰显）+ 玩家屏幕右侧蓝色顶/底半径箭头 + 玩家屏幕左侧橙色平均直径箭头。箭头方向按相机屏幕右方向投影到水平面计算，旋转视角仍保持“左橙右蓝”。
- **高度即时响应**：修复拖动预览只更新位置未更新 `height_m` 的问题；拖动中改走 `refresh_v4_parts`（不再重建相机/发射台），高度/锚定端/手柄点每帧跟随；释放才提交核心。
- **去掉边缘旧逻辑**：点击零件轮廓/屏幕边缘不再回落旧 ring/height 命中，不会静默改形状。
- **尺寸 0.05 m 步进**：长度、局部半径、平均直径拖动均按 0.05 m 网格量化（相对拖动起点，按下不跳变）。
- **auto_resize 即时联动**：拖动半径/平均直径时，直接相邻零件的共享接口半径在同一预览帧立即跟随；越界范围取自身与相邻件合法区间交集，与核心原子提交一致；取消开关时不联动。
- **保存/另存为**：仓库 `fixtures/` 只读，打开示例不再把 fixture 当保存目标；「保存」复制到 `文档/PCWEngine/designs/<craft>.pcwcraft.json`；新增「另存为…」文件对话框；状态栏常驻显示当前保存路径（可点击打开文件夹），保存/另存为 toast + 状态栏显示完整路径。
- **损毁零件消失**：`destroyed` 主集合体零件从 `refresh_v4_parts` 渲染列表移除，HP 记录仍保留在 HP 面板。
- **飞行参数面板**：`showPanels()` 恢复总开关；浮窗菜单「显示」/「全部显示」先调用 `showPanels()`再 `showPanel()`；移除非行星面板的 `isPlanetView` 强制隐藏；飞行页 `toggle_panels` 快捷键改用飞行页自身 `togglePanels()`。
- **可用测试载具**：新增 `fixtures/crafts/trainer_v5.pcwcraft.json`（真实核心 craft-serve 生成，无验证 warning；湿重 5717.4 kg，海平面推力 91281.8 N，TWR 1.63，Δv 4371 m/s）；默认打开路径指向该示例。
- **测试**：新增 `pcw_ui/tests/test_v6_fixes.py`；更新旧 v4/v5 手柄测试到简化手柄语义；修复 `test_engine` 事件帧到达顺序的竞态等待。

## 真实窗口证据

- `screenshots/design_v6.png`：真实核心打开 trainer，设计页显示简化后的 5 个手柄（2 绿长度 + 顶/底蓝右 + 中橙左）、只读示例状态栏、保存路径提示与「另存为」。
- `screenshots/flight_v6.png`：真实核心飞行页，面板开关切换/恢复验证通过。
- `screenshots/flight_trainer_liftoff.png`：真实核心 trainer 点火后 4.5 s：高度 60.9 m、速度 27.2 m/s、垂直速度 +27.15 m/s、发动机燃烧中（真实物理，非 Mock）。

## 测试结果

`pytest_ui.txt`：`189 passed, 1 warning in 37.49s`（完整 `pcw_ui/tests`，真实 Qt 平台）。

## 尚未完成（不冒充完成）

- 真实 3D 星球 / CelestialScene 重做、真实比例 3D 轨迹（去掉右下角 2D Canvas 星球卡片与行星视图“高度夸张 ×19”局部框）。
- 核心调试模式 `debug.infinite_fuel`（燃料为 0 仍可燃烧）与可选重力/推力倍率。
- 核心 `FrameGraph` 多天体树通过协议/UI 暴露。
