# PCWEngine UI v4.1 修复证据报告（U1–U6）

> 依据：`agent_docs/07_ui_fix_v4_1.md`（冲突时优先于 v4 文档）。
> 所有权：只修改 `pcw_ui/**`、`docs/UI_DESIGN.md`、`reports/ui_redesign/v4_1/**`；
> 未改动 `crates/**`、`tools/**`、`fixtures/**`、`scenarios/**`、`agent_docs/**`、`reports/core/**`；
> v3/v4 旧代码、旧测试、旧报告保留；未执行 git commit / push。
>
> **Mock 与真实核心严格分开标注**：U1 切页、U3 圆台、U4 手柄、完整链路为真实桌面窗口 + Mock 控制器/核心；
> U2 首帧与 U5 核心编辑约束探测为真实 `pcw-headless.exe` 核心。

---

## 0. 本轮收尾改动摘要

1. **DrainViewport 关闭方案：保留**（不回退）
   - 新增 `pcw_ui/qml_v4/DrainViewport.qml`：仅在窗口关闭阶段激活的 1×1 Offscreen `View3D`，用于排空 Qt Quick 3D
     资源清理队列。`AppRoot.qml` 通过 `Loader { active: app.draining }` 挂载；正常运行不渲染。
   - `pcw_ui/v4/shell.py::close()`：置 `draining=True` → 泵出 drain 帧 → 清空页面并卸载 → 销毁旧控制器 →
     清空 context → `view.close()` → `deleteLater()`；缓存 `rootContext()` 包装对象避免 GC 后 context property 变 null。
   - 实测：真实窗口 `--suite switches` 退出码 0、stderr 0 字节（无 `Pending resource cleanup queue not empty...`）。
   - 未使用关闭 Qt 消息处理器/屏蔽日志的方式消音。

2. **真实窗口等半径圆柱不可见（U3 回归中发现的真实渲染缺陷）：已修复**
   - 根因：Qt 6.12 下 `MeshLibrary.geometry(gid)` 跨 QML binding/Model 复用同一个缓存的 `QQuick3DGeometry`
     时，新建/重建的 `Model` 可能绑定到已失效的缓存对象而不可见；非等半径圆台因 gid 不同新建几何对象而正常。
   - 修复：`pcw_ui/v4/mesh.py::MeshLibrary.geometry()` 每次 QML 求值返回**新的** `QQuick3DGeometry` 并 `setParent(self)` 保活；
     `build_revolved_mesh` 解析法线对精确圆柱去除负零 `ny`。
   - 实测：等半径 `1.0/1.0/2.9` 控制舱/储罐在真实窗口可见（修复前截图像素为背景 `(13,17,23)`，修复后 `(74,84,93)`）。

3. **U1 生命周期 / 字体与枚举**
   - 切页顺序：先隐藏/卸载旧页 → 销毁旧控制器 → 注入新 `backend`/`sceneBridge`/`layout` → 加载新页；
     共享窗口累计关闭 40 次页面场景，全部 `frameSwapped` 回调断开。
   - `ShapeNode.qml` / `Scene3D.qml` 不再直接依赖可空全局 `bridge`，页面显式传入 `sceneBridge`；
     `DesignPageController` / `FlightPageController` 通过 `Property("QVariant", ...)` 暴露 `sceneBridge`（QML 不能读取 Python `@property`），
     并提供 `resizeScene(w,h)`。
   - `Theme.canvasFont()` 字体族加引号；`PlanetView.qml` 纹理过滤改为 `Texture.Linear`（已定义枚举）。

4. **U2 姿态唯一转换**
   - `pcw_ui/render/frames.py`：`quat_enu_to_render(q_enu) = R_x(-90°) * q_enu`，`attitude_render_from_core(derived)` 唯一入口；
     `flight_page.py` 把渲染坐标四元数交给 `scene_adapter`。
   - `MockCraftServeClient` 发射台姿态改为真实 ENU 语义（非单位四元数）；单测覆盖方位/俯仰/滚转及轴映射。

5. **U3 连续回转网格**
   - 删除 `_frustum_shapes` 的 8 段叠圆柱；`pcw_ui/v4/mesh.py::build_revolved_mesh()` 生成单一连续回转体：
     默认 64 周向分段、2 个共享环、128 侧面顶点 + 130 端盖顶点、解析法线、端盖法线独立、无重叠带。
   - 喷管钟形网格 64 段（`get_bell_mesh`）；手柄叠加层独立于模型，不再每层生成黄块。

6. **U4 整圈圆环与带符号限幅**
   - 顶/底环各 96 段折线（97 采样点）投影到屏幕；命中=点到投影折线最短距离；环阈值 12 px、高度手柄 14 px。
   - 径向拖动使用按下时记录的环心 `C`、径向单位向量 `d0`、初始投影 `s0` 与带符号投影 `s=dot(hit-C,d0)`：
     `r_raw = r0 + (s-s0)`，`r = clamp(r_raw, r_min, r_max)`；越界钳在边界，不翻面/不瞬移/轴心不动。
   - 高度拖动使用带符号竖直轴投影并限幅 `[h_min, h_max]`；固定端平面不变；拖动全程相机状态不变。

7. **U5 节点占用锁定**
   - `_part_node_locks` 优先读取核心 `CraftAnalysis.parts[].node_occupancy / geometry_locks`（`occupancy_source="core"`），
     缺失时按 `connections/attach_parent/attach_node` 推导；占用端环不可用、字段禁用并写明“已连接 · 锁定”。
   - 组件 `setGeometry` 提交前做 UI 预检；核心拒绝时回滚并显示核心错误。
   - **核心端已落地**：真实 `pcw-headless.exe craft-serve` 对已占用 `top` 的 `set_geometry(r_top_m=1.4)` 返回
     `ok=false, code=node_occupied, revision_after=0`（见 `node_lock.json.real_core_probe`，`core_enforcement_pending=false`）。

8. **行星视图稳定性**
   - `FlightPageController._update_scene_visuals()` 在行星视图时不再更新被隐藏的飞船 `Scene3D`
     （避免 Qt 6.12 隐藏 View3D 上的 fxChanged 重入）；模拟/遥测/轨迹轮询继续运行。
   - 证据脚本修复：首次 `grabWindow()`/切回飞船后延后一帧抓图（Qt 6.12 未曝光/未重绘的 QQuickView 抓图会阻塞）；
     行星视图属性读 `earthTextureUrl`（原脚本误读不存在的 `earthUrl` 导致定时器异常挂起）。

---

## 1. U1：切页生命周期与 QML 警告（真实窗口，Mock 页面控制器）

命令：

```powershell
& D:\app\Python312\python.exe -u pcw_ui\evidence_v4_1.py --suite switches
```

真实结果（`page_switch_warnings.log` / `.json` / `regression_window.json`）：

- 10 轮 × 5 次切页 = **50 次**：`home → design → flight → design → flight → home`
- 每步顶层可见图形窗口数 = **1**（`max_visible_windows=1`，`always_one_visible_window=true`，可见顶层 widget 0）
- `qt_warning_count=0`、`qt_error_count=0`、`python_exception_count=0`
- `TypeError=0`、`ReferenceError=0`、`_swapped_times` 异常=0
- `teardown_entries=40`，`all_frame_callbacks_disconnected=true`
- 进程退出码 `0`，stderr 长度 `0`（无 Qt Quick3D cleanup queue 警告，DrainViewport 生效）
- 真实核心首帧套件与完整链路套件内同样 `qt_warnings=0 / qt_errors=0 / py_exceptions=0`。

---

## 2. U2：真实核心首帧竖直（真实核心 `pcw-headless.exe` + 真实桌面窗口）

命令：

```powershell
& D:\app\Python312\python.exe -u pcw_ui\evidence_v4_1.py --suite real_flight
```

证据：`real_core_orientation.json`、`real_core_first_frame.png`（同 `screenshots/real_core_first_frame.png`）。

| 字段 | 真实值 |
|---|---|
| service_ready / service_status | `true` / `真实核心飞行（v4 core）` |
| service_detail | `EngineDriver · pcw-headless.exe · fixtures/crafts/mvp_v4.pcwcraft.json` |
| first_frame_seen / frame_name | `true` / `Earth` |
| `position_frame_m` | `[6371003.32041319, 0.0, 0.0]` |
| `com_local_m` | `[0.0, -3.159586810245706, -0.0]` |
| `attitude`（核心 craft-local→ENU） | `[0.7071067811865476, 0.7071067811865476, 0.0, 0.0]` |
| ENU→render 后（唯一入口） | `[1.0, 0.0, 0.0, 0.0]` |
| 场景火箭四元数 | `[1.0, 0.0, 0.0, 0.0]` |
| 火箭 +Y 世界方向 | `[0.0, 1.0, 0.0]` |
| 主轴投影 `axis_screen_dx_px` / `length_px` | `0.0` / `98.3235` |
| 相对屏幕上方倾角 `tilt_from_screen_up_deg` | `0.0°`（容差 2.0°，`upright=true`） |
| 质心屏幕锚点 / 中心误差 | `[660.0, 400.0]` / `0.0 px` |
| 相机 | `mode=locked`、`yaw=32.0`、`pitch=10.5`、`dist=21.2056`、`locked_target=[0,0,0]` |
| 窗口 | 1 个可见窗口 `PCWEngine · v4` 1320×800（截图 1650×1000 @dpr1.25） |

截图见 `screenshots/real_core_first_frame.png`：箭体竖直、质心居中、3D 双环围绕火箭。

---

## 3. U3：单一连续回转圆台（真实桌面窗口 + Mock 核心包；非真实核心物理）

命令：

```powershell
& D:\app\Python312\python.exe -u pcw_ui\evidence_v4_1.py --suite design
```

证据：`frustum_payload.json`、`frustum_continuous.png`、`design_evidence.json`。

- 测试件：`tank_steel_kerolox` 根零件，`r_bottom=1.2, r_top=0.6, height=3.5`（非等半径）
- `shape_count=1`、`no_cyl_stacked_shapes=true`、`single_mesh=true`，`mesh_gid=frustum:1.20000:0.60000:3.50000:64`
- 网格统计：`slices=64`、`rings=2`、`side_vertices=128`、`cap_vertices=130`、`vertex_count=258`、
  `triangle_count=256`、`shared_ring_vertices=true`、`analytic_normals=true`、`independent_cap_normals=true`、
  `overlap_bands=0`、`stacked_cylinders=false`、`contains_seam_duplicate_ring=false`
- 等半径 `1.0/1.0/2.9`（控制舱）同样走单一连续网格管线，真实窗口可见（`handle_ring_full.png` 中箭体正常显示）
- 截图 `frustum_continuous.png` 肉眼可见单一平滑圆台轮廓，无叠圆柱/层带；`design_evidence.json.qt_messages` 为 0 warning / 0 error / 0 Python exception。
- 说明：该套件使用 Mock 核心文档驱动 `DesignPageController` 的真实窗口渲染，**不冒充真实核心分析**；真实核心的 `frustum`/`set_geometry` 行为由核心单测与本报告 U5 探针覆盖。

---

## 4. U4：整圈圆环命中与越界钳制（真实桌面窗口 + Mock 核心）

命令：同上 `--suite design`

### 4.1 整圈命中：`handle_ring_full.json` + `handle_ring_full.png`

- 选中控制舱：顶环（橙）/底环（蓝）各 `sample_points=97`、`segments=96`。
- 每个环在 0°/45°/90°/135°/180°/225°/270°/315° 共 8 个方位：
  `all_8_azimuths_hit=true`（按下均进入 `drag_mode="handle"` 且 `hit_kind` 为对应 top/bottom）、
  `all_8px_outer_hit=true`（沿投影折线局部外法线偏移 8 px 仍命中）、
  `all_20px_outer_miss=true`（偏移 20 px 不误命中本环；225° 处会命中相邻高度手柄，属正常最近手柄）。
- 45° 悬停：`hover_kind="bottom"`、`cursor_near_ring=true`，最近命中点高亮（截图 `handle_ring_full.png`）。

### 4.2 径向越界：`handle_clamp_trace.json`

- `r0=1.0`、`r_min=0.15`、`r_max=5.0`；鼠标从右侧拖过轴线到左侧，采样
  `[1.0, 0.8, 0.5, 0.3, 0.1, 0.0, -0.2, -0.5, -1.0]`。
- `max_axis_drift_px=0.000104`（轴心投影不漂移）
- `min_signed_side_px=328.9119`（手柄屏幕侧始终在轴线同侧，不翻面/不越过轴线）
- `monotonic_decreasing_to_r_min=true`、`clamped_at_r_min_after_crossing_axis=true`
- `camera_unchanged_all_samples=true`（拖动中相机不动）
- 松开后提交核心：`core_r_bottom_after_release=0.15`，`preview_cleared_after_release=true`（预览/核心/overlay 一致）

### 4.3 高度越界：`handle_clamp_trace.json`

- `h0=2.9`、`h_min=0.3`、`h_max=12.0`，底端固定平面 `bottom_plane_initial_m=-1.45`
- `camera_unchanged_all_samples=true`、`all_samples_clamped=true`、`bottom_plane_fixed_all_samples=true`
- 松开后 `core_height_after_release=12.0`、`core_bottom_plane_after_release=-1.45`

---

## 5. U5：节点占用锁定（真实窗口 + Mock 行为；真实核心拒绝已联调）

证据：`node_lock.json`、`design_evidence.json.node_lock`

### 5.1 UI + Mock 核心行为（真实窗口，Mock）

- 演示件 `ctrl → tank → engine`：储罐 `selectedInfo`：
  `r_top_locked=true, r_bottom_locked=true, height_locked=true, geometry_locked=true, top_occupied=true, bottom_occupied=true, occupancy_source="core"`；
  顶部/底部环 `available=false`、`height_handles=0`；按锁定环不进入 handle 模式；属性字段禁用并提示
  `两端均已连接，拆下任一端后可调整`。
- UI 预检：对锁定端调用 `setGeometry` 被拒，revision 不变；Mock 核心自身也返回 `node_occupied` 且 revision 不变。
- 拆下发动机后：`r_bottom_locked=false, height_locked=false, geometry_locked=false`，仅底端环可用、出现 1 个高度手柄；
  仅改底端 `r_bottom 1.0→1.2` 成功（revision 3→4，`core_r_bottom_m=1.2`，`core_r_top_m=1.0`，`core_height_m=3.5`）；
  再尝试改锁定顶端 `r_top` 被拒（revision 4→4，提示需先拆下连接该端的子件）。

### 5.2 真实核心探针（`pcw-headless.exe craft-serve`，真实核心）

- `available=true, started=true, open_fixture_parts=3, has_connections=true`
- 储罐 uid=1：`node_occupancy={"bottom":"occupied","top":"occupied"}`、
  `geometry_locks={"bottom":true,"height":true,"top":true}`、`attach_parent=0, attach_node="bottom"`
- 对已占用 top 提交 `set_geometry(r_top_m=1.4)`：
  `accepted=false, code="node_occupied"`，消息说明 top 被 parent uid=0 的 bottom 占用、需先拆连接，`revision_after=0`（未改变）
- 结论：`core_node_occupancy_implemented=true`、`core_rejects_occupied_radius=true`、`core_enforcement_pending=false`。
  UI 侧 `_part_node_locks` 已以核心字段为权威（`occupancy_source="core"`），联动后无需再靠 connections 猜测。

---

## 6. 全链路与单窗口（真实桌面窗口 + Mock 核心，单一窗口内）

命令：

```powershell
& D:\app\Python312\python.exe -u pcw_ui\evidence_v4_1.py --suite chain
```

证据：`full_chain.json`、`full_chain.log`、`full_chain_design.png` / `full_chain_flight.png` /
`full_chain_planet.png` / `full_chain_impact.png`、`chain_saved_v4_1.pcwcraft.json`。

- 全流程 5 个观测点窗口数 `[1, 1, 1, 1, 1]`，控制器依次 `DesignPageController → FlightPageController ×3 → HomeController`，
  `always_one_window=true`；`full_chain.ok=true`。
- 设计→保存：`service_ready=true`、3 零件、`saveAs` 落盘 `chain_saved_v4_1.pcwcraft.json`（2157 B，存在）。
- 试飞：在同一窗口加载同一 `FlightPageController`（`from_design=true`、`same_shell_controller=true`），首视图 `ship`。
- Space 下一级：`handleKeyPressed(Space)` 返回 `true`，`stage_index=1`、`engine_active=true`、`mock_time=0.7 s`。
- 行星视图：`view_mode=planet`、`trajectory_ready=true`、轨迹行（高度 8.6 m / 速度 7.8 m/s / 远地点 12.9 m / 近地点 0.0 m / 历史/预测采样 3/6）、
  `earthTextureUrl` 就绪、`planetPayload` 含 history/predicted 轨迹与 marker/launch。
- 地面撞击/爆炸：事件 `GroundContact → GroundImpact → Explosion → PartDamaged → PartDestroyed → Landed`，
  `fx_active=true`、`fx_shape_count=86`；HP：控制舱 37.3/160（严重受损），储罐/发动机 0（已损毁）。
- `qt_warnings=0 / qt_errors=0 / py_exceptions=0`。
- 标注：该链路为 **Mock 核心确定性演示**（非物理/非真实核心）。真实核心 MVP 夹具海平面 TWR≈0.73、`launch_clamp=true`，
  当前无法产生离地上升与撞击爆炸链，详见 v4 文档第 11 节与 07 修复单第 7 节。

---

## 7. 全量测试（真实执行）

命令：

```powershell
& D:\app\Python312\python.exe -m pytest pcw_ui\tests -q
```

真实结果（`pytest_v4_1.txt`，exit code 0）：**173 passed, 1 warning in 37.71s**
（warning 为第三方 `dash/testing/plugin.py` 的 pytest 弃用提示，与本项目代码无关）。
包含 v4.1 新增 `pcw_ui/tests/test_v4_1_fixes.py`：10 passed（ENU 姿态、连续回转网格、整圈手柄/带符号钳制、节点锁定等）；
v3/v4 旧测试全部保留并通过。

`py_compile`：`pcw_ui/v4/mesh.py`、`shell.py`、`design_page.py`、`flight_page.py`、`evidence_v4_1.py` 通过。

---

## 8. 证据文件索引

| 文件 | 类型 | 说明 |
|---|---|---|
| `page_switch_warnings.log` / `.json` | 真实窗口 + Mock | U1：50 次切页，0 警告/0 异常/1 窗口 |
| `regression_window.json` | 真实窗口 + Mock | U1：窗口计数、帧回调断开、场景 teardown |
| `real_core_orientation.json` | **真实核心** | U2：首帧姿态/投影/质心/四元数 |
| `real_core_first_frame.png`（`screenshots/` 同图） | **真实核心** | U2：真实核心首帧截图（箭体竖直） |
| `frustum_payload.json` | 真实窗口 + Mock | U3：单一连续 mesh 断言与网格统计 |
| `frustum_continuous.png`（`screenshots/` 同图） | 真实窗口 + Mock | U3：非等半径圆台近景 |
| `handle_ring_full.json` | 真实窗口 + Mock | U4：96 段环、8 方位命中/8px/20px |
| `handle_ring_full.png`（`screenshots/` 同图） | 真实窗口 + Mock | U4：双环+悬停高亮+可见箭体 |
| `handle_clamp_trace.json` | 真实窗口 + Mock | U4：径向/高度越界钳制轨迹与相机不变 |
| `node_lock.json` | 真实窗口+Mock；**含真实核心探针** | U5：锁定/禁用/拆件解锁/核心 `node_occupied` |
| `design_evidence.json` | 真实窗口 + Mock | design 套件聚合结果与 Qt 消息统计 |
| `full_chain.json` / `.log` / 4 张 png | 真实窗口 + Mock | 完整设计→保存→同窗试飞→行星→撞击链路 |
| `chain_saved_v4_1.pcwcraft.json` | Mock 核心输出 | 链路中另存的原生包 |
| `pytest_v4_1.txt` | 真实执行 | 全量 pytest 日志（173 passed） |

---

## 9. 未完成 / 降级 / 需核心配合

1. **真实核心完整首飞链**：真实核心 MVP 夹具海平面 TWR≈0.73、`launch_clamp=true`，真实核心只能验证首帧/姿态/连接编辑，
   无法产生离地上升→撞击→爆炸；完整链路截图与数值来自 Mock（已明确标注）。是否调整夹具/发动机参数由核心/夹具另行决定，UI 不伪造。
2. **`position_frame_m` 为地心 ECI**：真实首帧 `[6371003.32, 0, 0]`；UI 已按显示换算处理，真实行星视图的 apo/peri 仍以核心返回为准（当前为 null/0 占位）。
3. **`Geometry` 缓存策略**：当前每次 QML 求值新建 `QQuick3DGeometry` 并由 `MeshLibrary` 保活；单次会话重建次数有限，
   但长会话高频重建会累积少量原生几何对象（每个约 11 KB），后续可在 Qt 6.12 上引入带生命周期回收的按 Model 绑定缓存。
4. **行星视图隐藏 Scene3D 的更新门控**：仅在行星视图跳过飞船 3D 视觉更新（模拟/遥测/轨迹仍运行），切回飞船后下一 tick 恢复姿态/羽流同步；
   若后续 Qt 版本修复隐藏 View3D 的 fxChanged 重入问题，可移除该门控。
5. **DrainViewport 为 Qt 6.12 退出阶段内部清理队列的兜底**：运行期 0 警告、退出 stderr 0；不影响正常渲染，但属于 Qt Quick 3D 6.12
   资源队列的已知行为，升级 Qt 后应重新评估是否还需要该 drain 帧。