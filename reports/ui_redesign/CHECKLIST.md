# PCWEngine UI 重做 · 验收对照清单（CHECKLIST）

> 对照 `agent_docs/02_ui_layer.md` 第 2 节（旧界面批评）、第 6 节（交付物）、第 7 节（验收清单）逐条给出结果与证据。
> 最近一次全量验证：**2026-12-28**，1600×1000 / DPR 1.0（自动化），`--ui-smoke` `ok:true`，`--evidence-dir reports/ui_redesign` `ok:true`（37/37 项检查通过），`pytest pcw_ui/tests` **18 passed**。

## 0. 交付物

| 交付物 | 路径 | 状态 |
|---|---|---|
| 设计规范（含实现落地对照 §9） | `docs/UI_DESIGN.md` | ✅ v1.1 |
| 实现代码 | `pcw_ui/**`（`model/ render/ engine/ ui/ qml/ assets/ tests/ __main__.py smoke.py`） | ✅ |
| 截图证据 | `reports/ui_redesign/01…08_*.png`、`09_after_cutoff.png`、`10_after_reset.png`、`legacy_*.png`（12 张） | ✅ |
| 实测数据 | `reports/ui_redesign/measurements.md`、`measurements.json`（原始结构化数据） | ✅ |
| 本清单 | `reports/ui_redesign/CHECKLIST.md` | ✅ |

未改动 `pcw_ui/**`、`docs/UI_DESIGN.md`、`reports/ui_redesign/**` 以外的任何文件（核心、`tools/pcwformats`、`fixtures/**`、`scenarios/**` 均只读消费）。无新增第三方依赖（PySide6 6.12.1 / Qt 6.12.1 已有）。

## 1. 启动与验证命令

```powershell
# 交互启动（默认载具 fixtures/crafts/new.pcwcraft.json；缺失自动回退 scenarios/rocket_first_flight.json）
D:\app\Python312\python.exe -m pcw_ui

# 指定文件（原生包 / 旧场景 / 外部 XML 只读桥接）
D:\app\Python312\python.exe -m pcw_ui fixtures\crafts\new.pcwcraft.json
D:\app\Python312\python.exe -m pcw_ui scenarios\rocket_first_flight.json
D:\app\Python312\python.exe -m pcw_ui fixtures\jno\__new__.xml

# 自动化
D:\app\Python312\python.exe -m pcw_ui --ui-smoke --screenshot prelaunch.png
D:\app\Python312\python.exe -m pcw_ui --evidence-dir reports\ui_redesign
D:\app\Python312\python.exe -m pytest pcw_ui/tests -q
```

## 2. 第 2 节旧界面批评 → 解决情况

| # | 旧问题 | 结果 | 证据 |
|---|---|---|---|
| 1 | 调试面板观感（黑底/细蓝线/等宽/中英堆叠） | **已解决**：统一 `Theme` tokens（玻璃底 `rgba(10,18,30,0.72)`、高光描边、琥珀主操作 `#FF9A3D`、青蓝数据 `#4DA3FF`）；中文主标签 `Microsoft YaHei UI`，英文仅作 `def`/`Δv`/`TWR` 小号次级；大数字 28–34 px。 | `01_prelaunch.png`、`05_flight_hud.png`、`Theme.qml` |
| 2 | 布局失衡（左下/右下/底长条大片空白，火箭偏小） | **已解决**：左卡待发=摘要+零件列表（5 项含乘员）、飞行=遥测大数字；右卡=部件详情/事件/提示（未选中时引导卡+warnings）；底坞收窄为 620×84 居中；相机按两侧面板间可见区取距，火箭占画面高约 55–60%，位于面板之间。 | `01/02/05/07/08`、`layout_metrics` 单测 |
| 3 | 3D 模型像积木（红锥灰筒、无细节、发射台灰板黑棍、背景平） | **基本解决（自研风格化实现）**：按 manifest 尺寸/位置/朝向数据驱动的参数化图元模型——返回舱（球冠+舷窗+防热裙）、储罐（穹顶+黄黑警示带+角色色环+级间套环+电缆槽）、发动机（推力架/泵组/铜管/铜喉环/钟形喷管）、伞舱（黄色罐体+箍+安装耳）；发射台（混凝土甲板+黄黑警示环+导流槽+蓝色安装环+4 夹具+4 灯柱+挡焰墙）、格构塔架（腿/横梁/X 斜撑/平台/乘务臂/脐带臂/泛光灯/避雷针）、草地+远山。**与任务书差异**：因本机 Qt 6.12 运行时只认自有 `.mesh`、不读 GLB，未用 GLB/lathe 网格，而是内置图元组合（GLB 资产仍保留入库，见 `docs/UI_DESIGN.md` §9.1）。 | `01/02/03`、`04_liftoff.png`、`legacy_*.png` |
| 4 | 光照材质平（无 AO/阴影/Bloom/色调） | **部分解决**：已启用 `SkyBox(day_sky.hdr)` 环境光、Filmic Tonemap、MSAA High、SSAO(AO)、大气雾、三点方向光+太阳阴影（`castsShadow`）。**未实现**：Glow/Bloom、Vignette、FXAA、ColorAdjustments（本 Qt 构建的 `SceneEnvironment` 未暴露，`ExtendedSceneEnvironment` 不可用）；阴影在现有构图下可见度较弱。材质分层（金属度/粗糙度/自发光/贴图）已按部件材质区分。 | `Scene3D.qml`、`01/03/05`、`docs/UI_DESIGN.md` §9.2/§9.7 |
| 5 | 尾焰廉价（单橙锥、无内核/烟/点光） | **部分解决**：三层无光锥叠加尾焰（外焰/中焰/白热内芯）+ 喷口光团 + 发动机 PointLight，随 `flameLevel=thrust_n/额定推力` 缩放与 200 ms 脉动，熄火即灭；地烟为 22 个程序化烟团沿台面扩散上升。点火后箭体底部与台面被暖光照亮。**未实现**：青蓝马赫环、升空尾迹烟柱、离台扬尘环（`ParticleSystem3D` 在本机验证不可见且拖慢帧率，改为确定性实现）。 | `03_ignition.png`、`04_liftoff.png`、`05_flight_hud.png`、`09_after_cutoff.png` |
| 6 | 交互身份错误（按 def_id） | **已解决**：全链路 `uid`：`CraftPart.uid → ScenePart.uid → PickPart.uid → RenderFrame → bridge.selectedUid/hoveredUid → QML 高亮壳/标注/详情/列表`；同 def 多实例单测通过；`crew_member`（render=false）不出节点但可从列表/信息卡按 uid 选中。 | `test_same_def_two_instances_keep_distinct_uids`、`test_orbit_camera_projects_and_picks_uid`、`02_part_selected.png`、`--ui-smoke`（`select_by_uid`/`crew_list_selectable`） |
| 7 | 状态与动效缺失（待发/飞行无区分、无控件态、快捷键堆底部） | **已解决**：阶段机 `待机待发 / 点火 / 上升 / 关机滑行 / 已着陆` 驱动顶栏胶囊、左卡变形、主按钮文案配色；自定义控件均带 hover/pressed/disabled（`PillButton/PrimaryButton/IconButton/ThrottleSlider/TabBar/SegmentedControl`）；玻璃面板/Toast/弹层 140–260 ms ease-out；快捷键统一收进 `?` 帮助弹层（`06_help.png`），主界面无常驻快捷键长文。 | `01→03→05→09→10`、`06_help.png`、`test_ui_smoke.py` |
| 8 | 导入与数据路径（只加载内置场景） | **已解决**：默认 `fixtures/crafts/new.pcwcraft.json`（失败自动回退旧场景）；原生包/旧场景/外部 XML 统一 `CraftPackage → CraftDocument`；外部 XML 仅经 `tools/pcwformats.load_craft` 只读桥接（入口文案“导入外部存档（临时桥接）”，chip“外部导入 · 临时桥接”，载入 toast 声明只读不回写），文件哈希/mtime 前后一致；`tools/pcwformats` 不可用时给中文错误。 | `test_external_xml_bridge_is_read_only`、实测 UI 载入 `fixtures/jno/__new__.xml` → chip「外部导入 · 临时桥接」、5 件/4 渲染/standby；`test_native_fixture_loads_as_pcw_craft_1` |

## 3. 第 7 节验收清单（全部满足项逐条）

| # | 验收项 | 结果 | 证据（文件/字段/测试） |
|---|---|---|---|
| 1 | **默认启动**：默认展示原生 “New”：4 可见件位置/朝向/尺寸与 manifest 一致、无缝隙穿插；`crew_member` 不渲染但在列表/信息中；未就绪回退旧场景 | ✅ | `--ui-smoke`：`package_path=fixtures/crafts/new.pcwcraft.json`、`doc_format=pcw.craft/1`、`parts_total=5`、`parts_rendered=4`、`uids=[0,1,2,3,4]`、`scene_parts=4=qml_part_nodes`、`crew_uid_probe=4`、`crew_list_selectable=true`；`01_prelaunch.png` 左列显示“乘员 80 kg 不渲染”且 3D 无该节点；`default_package_path` 逻辑与回退见 `package.py` + 旧场景回归 `legacy_*.png` |
| 2 | **外部桥接入口**：经 `pcwformats.load_craft` 只读打开并展示；不改写用户存档；不可用时清晰中文错误 | ✅ | 单测 `test_external_xml_bridge_is_read_only`（origin=external、source_kind=jno-xml、label“外部导入 · 临时桥接”、源文件 sha256+mtime 不变）；UI 实测载入 `fixtures/jno/__new__.xml`：`loaded True / chip 外部导入 · 临时桥接 / 5 件 / 4 节点 / standby`；`pcwformats_status()` = `{available: True, has_load_craft: True}`；加载失败路径 `_fail_load` 中文 toast/错误帘（`test_invalid_package_is_rejected_with_package_error` 覆盖非法包） |
| 3 | **首飞基准**：点火并节流 100% → 真实点火特效与事件、离台、`clearance_m` 与垂直速度上升、总质量/推进剂下降、推力/推重比正常；关机尾焰熄灭推力归零；重置可重复飞行 | ✅ | `measurements.md` §2 表（全部来自核心帧）：待机 `clearance≈0, vs=0, mass=11963.3, prop=9458.4, thrust=0, engine_active=False` → 点火 `clearance=0.57 m, vs=+1.62, prop=9427.0, thrust=156.0 kN, TWR≈1.33, engine_active=True` → 离台 `2.32 m, vs=+3.59, prop=9389.3` → 飞行 HUD `21.38 m, vs=+11.70, prop=9238.4, mass=11743.2` → 关机（节流归零）`thrust=0.0, engine_active=False`，`propellant_stops_at_cutoff=true`（0.9 s 内推进剂不变）→ 重置后 `phase=待机待发`、`generation+1`、首帧 `tick=0`、`mass/propellant` 恢复初值、`engine_active=false`、`clearance≈0`；截图 `03/04/05/09/10`；检查项 `ignition_ok/ignition_thrust_positive/propellant_below_initial/liftoff_ok/cutoff_ok/propellant_stops_at_cutoff/reset_new_generation/reset_tick_le_1/reset_phase_standby/reset_engine_off/reset_altitude_zero/reset_mass_restored` 全 PASS |
| 4 | **视觉达标**（逐条见第 2 节表）：白天发射场 + 阴影/雾/AO/Bloom；模型细节/材质/过渡；尾焰白热内核/激波/烟/点光随节流；玻璃 HUD tokens/字体/中文为主/无空白；1280×720 与 1920×1080 无重叠裁切；截图齐全 | ✅（含已披露差异） | 见 §2 表 #3–#5：发射场/材质/AO/雾/Filmic/分层尾焰/地烟/点光/震动均已实现并截图；**Glow(Bloom)、马赫环、尾迹烟柱、扬尘环未实现**（Qt 构建限制 / 确定性取舍，已在 `docs/UI_DESIGN.md` §9.2/§9.3/§9.7 如实说明）；HUD 无空白/无中英堆叠：`01/02/05/06/07/08`；响应式：`07_layout_1280x720.png`（1280×720）、`08_layout_1920x1080.png`（1920×1080，实测窗口尺寸 `[1920,1080]`），`layout_metrics` 4 断点单测 |
| 5 | **交互达标**：轨道相机（右键/中键/滚轮/F/H/双击）顺滑；点击每个零件（含同 def 多实例）正确选中/高亮/详情；发射/节流滑杆与快捷键/暂停/时间倍率/重置/跟随/帮助/打开拖入包或 XML 可用；状态转换符合描述 | ✅ | 相机与拾取数学单测（每个渲染 uid 投影-反投射均可命中自身，缩放/重置断言）；`--ui-smoke` `select_by_uid`/`crew_list_selectable` 与 `reset_ok`；`02_part_selected.png`（选中储罐：3D 高亮壳+标注+详情卡）；`06_help.png`（快捷键说明与跟随/震动开关）；`--evidence-dir` 依次触发 `selectPartByDef / triggerPrimaryAction / setThrottle(0) / toggleHelp / resetMission / loadPackagePath(旧场景) / triggerPrimaryAction` 均生效；快捷键绑定在 `Main.qml` 与帮助弹层一致 |
| 6 | **性能**：1600×1000 飞行态（点火后约 5–8 s、节流 100%）平均 FPS ≥ 50；待发无卡顿；冷启动写入报告 | ✅ | 测量方法：`QtSceneView.reset_fps_window()` + 每 0.8 s 读取 `window_fps()`（3 个连续窗口）。本次证据运行：飞行态采样 `[102.9, 102.6, 103.1]`，**均值 102.9 FPS**（p95 帧时 14.9 ms）；空闲/待发 `138.8 FPS`（p95 8.3 ms）；冷启动 `controller_init 0.67 s → 首帧 0.976 s`（目标 ≤ 6 s）；`--ui-smoke` 最近一次另测 `window_1s=107`、`controller_init=0.61 s`、冷启动 `0.925 s`、0 条 Qt 消息。见 `measurements.md` §3 |
| 7 | **测试与回归**：`pytest pcw_ui/tests` 全过；`--ui-smoke`、`--evidence-dir` 更新并跑通；旧场景仍可运行；未改动核心/格式/夹具/场景/他人文档 | ✅ | `pytest`：**18 passed**（模型/包/uid/外部桥接/布局/相机拾取/图元/降级/驱动两例/UI 冒烟）；`--ui-smoke` `ok:true`（14 项检查全 true、0 条 Qt/QML 消息）；`--evidence-dir` `ok:true`（37 项检查全 true）；旧场景 `legacy_first_flight.png`、`legacy_ignition.png`（兼容场景 3 件/3 节点、点火后 engineOn）；`pcw_ui.smoke` 旧工具仍通过；所有权边界未越界 |
| 8 | **文档齐全**：`docs/UI_DESIGN.md`、`CHECKLIST.md`、`measurements.md/json` 与全部截图存在且一致 | ✅ | 本文件、`docs/UI_DESIGN.md`（v1.1，含 §9 实现对照）、`measurements.md/json`、12 张 PNG 全部位于 `reports/ui_redesign/`，数值与截图时间点一一对应（`stages` 键与截图名对应） |

## 4. 实测数据摘要（来自 `measurements.json`）

| 阶段 | 截图 | Tick | T+ (s) | 离地高度 clearance (m) | 垂直速度 (m/s) | 总质量 (kg) | 推进剂 (kg) | 推力 (kN) | 引擎 | HUD 阶段 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| 发射前 | 01_prelaunch | 55 | 2.75 | ≈0.00 | 0.00 | 11,963.3 | 9,458.4 | 0.0 | 关机 | 待机待发 |
| 选中储罐 | 02_part_selected | 70 | 3.50 | ≈0.00 | 0.00 | 11,963.3 | 9,458.4 | 0.0 | 关机 | 待机待发 |
| 点火 | 03_ignition | 91 | 4.55 | 0.57 | +1.62 | 11,931.8 | 9,427.0 | 156.0 | 工作中 | 上升 |
| 离台 | 04_liftoff | 103 | 5.15 | 2.32 | +3.59 | 11,894.1 | 9,389.3 | 156.0 | 工作中 | 上升 |
| 飞行 HUD | 05_flight_hud | 151 | 7.55 | 21.38 | +11.70 | 11,743.2 | 9,238.4 | 156.0 | 工作中 | 上升 |
| 关机（节流归零后滑行） | 09_after_cutoff | 316 | 15.80 | 233.33 | +24.79 | 11,306.2 | 8,801.4 | 0.0 | 关机 | 关机滑行 |
| 重置后 | 10_after_reset | 11 | 0.55 | ≈0.00 | 0.00 | 11,963.3 | 9,458.4 | 0.0 | 关机 | 待机待发 |

- 载具包：`D:\PCWEngine\fixtures\crafts\new.pcwcraft.json` · `pcw.craft/1` · 来源「原生载具」 · 规格行 `pcw.craft/1 · 5 件 · 2 级 · 湿重 11,963 kg` · 分析来源：核心 `craft_analysis`（推力 156.0 kN、TWR 1.33、Δv 3,879 m/s、干重 2,505 kg）。
- 部件：uid0 指令舱 Mk2（2.0×2.9×2.0）、uid1 伞舱、uid2 储罐·中（2.0×3.5×2.0）、uid3 化学发动机 M2（1.8×2.9×1.8）渲染；uid4 乘员 `render=false` 不渲染但可选（`selected_title=乘员`）。
- 旧场景回归：`scenarios/rocket_first_flight.json` → 标签「兼容场景」、3 件 / 3 节点、待机待发、点火 `engineOn=true`（`legacy_ignition.png`，T+00:02.9 离地 2.7 m）。
- Qt 消息：`qt_messages_total = 0`；QML 加载 0 警告 0 错误。

## 5. 测试清单（`pcw_ui/tests/`，18 passed）

- `conftest.py`：仓库根、原生夹具、旧场景、核心 exe 定位。
- `test_model_and_render_math.py`：默认包优先；原生夹具加载为 `pcw.craft/1`（5 件/4 渲染/乘员不渲染/uid 连续/命令清空）；旧场景适配；同 def 双实例 uid 区分与场景节点一一对应；非法包拒绝；外部 XML 只读桥接；视觉层命名/颜色/资产键兜底；布局 4 断点；场景构建（uid/资产/台面/塔架）；轨道相机投影 + 每 uid 拾取 + 缩放/重置；图元形状表与站点 payload 可序列化；核心无 `craft_analysis` 时摘要本地降级与顶栏规格行格式。
- `test_engine.py`：驱动旧场景（暂停冻结→满节流上升/质量下降→节流归零推力 0→重置 generation+1/tick≤1/质量恢复）；驱动原生包（首帧质量 >10 t、clearance≈0、未点火）。
- `test_ui_smoke.py`：`python -m pcw_ui --ui-smoke --screenshot` 退出码 0、`ok:true`、全检查项、字段断言、PNG 尺寸 1600×1000。

## 6. 遗留与后续建议

1. **渲染能力差异**：本机 Qt 6.12 无法运行时加载 GLB 且未暴露 Glow/Vignette/FXAA → 当前模型为参数化图元组合、后处理缺 Bloom；若升级 Qt 或改用自研 RHI/其他后端，可只替换 `render/qt_scene.py` + `qml/Scene3D.qml`，`primitives.py` 继续作为形状意图数据源。
2. **特效增强**：马赫环（轴向若干加法菱形/扁球）、升空尾迹烟柱、离台扬尘环、发动机内壁自发光增强。
3. **视觉打磨**：天空 HDR 层次较平（可加太阳盘/渐变）；高空视角草地纹理拉伸（可提高平铺次数或加过渡）；部分角度太阳阴影不明显。
4. **长期演进**：`CraftDocument` 已具备 `parts[uid]/stages/bounds/com` 编辑态结构，若未来做自研编辑器，可在 `model/` 增加写操作与 `pcw.craft/1` 序列化，不触碰核心物理；UI 层已隔离为可整体替换（见 `docs/UI_DESIGN.md` §8/§9.7）。