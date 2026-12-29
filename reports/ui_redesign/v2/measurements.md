# PCWEngine UI v2 · 测量与验收记录

- 生成时间：2026-12-29 12:39:33 · Qt 6.12.1
- 载具包：`D:\PCWEngine\fixtures\crafts\new.pcwcraft.json` · 格式 `native` · 场景 `new_benchmark`
- 启动到首帧可交互：3202 ms（含进程启动 + 核心握手 + catalog/craft_analysis/stage_plan 查询 + QML 加载）

## 1. 帧率（实测窗口平均 FPS）

| 阶段 | 平均 FPS | 窗口帧数 |
|---|---:|---:|
| 待机（静止，双环+全 HUD） | 62.6 | 94 |
| 点火/离地（尾焰 + 烟 + 相机跟随） | 82.1 | 95 |
| 上升段（尾焰 + 输入 + 遥测刷新） | 99.7 | 95 |
| 关机 + 降落伞（伞衣 + 下降） | 59.2 | 136 |

## 2. 相机稳定性：合成 20Hz→60Hz 时间线插值（锚点屏幕像素）

场景：20 Hz snapshots → 60 Hz render clock, rigid follow camera (yaw 32° pitch 10.5° fov 42° dist 21.67 m), vehicle acceleration 6.5 m/s² + 1.2 m/s² lateral, roll 2.5°, 4 s · 240 帧

| 指标 | v2（PoseTimeline + RenderClock + 刚性相机） | 对照：20Hz 保持 + 相机指数平滑（v1 做法） |
|---|---:|---:|
| 锚点残差（去 5 次趋势）标准差 px | 0.000 | 4.853 |
| 锚点残差峰峰值 px | 0.000 | 16.335 |
| 二阶差分 RMS px（逐帧抖动） | 0.000 | 14.270 |
| 二阶差分峰峰值 px | 0.000 | 41.952 |
| 单帧最大位移 px | 0.000 | 14.239 |
| 相对 60Hz 真值的跟踪误差 平均 px | 0.028 | 6.016 |
| 相对 60Hz 真值的跟踪误差 最大 px | 0.222 | 16.109 |
| 相对 60Hz 真值的跟踪误差 平均 m | 0.001 | 0.439 |
| 相对 60Hz 真值的跟踪误差 最大 m | 0.004 | 0.623 |

判定（残差标准差 < 0.5 px 且逐帧抖动量级正常）：**PASS**

### 2b. 真实首飞上升段实测（核心 20Hz 帧 → 60Hz 渲染，相机 `pose(with_shake=False)`）

- 采样数：222（约 12 ms 间隔取渲染后状态）
- 火箭质心锚点投影像素：均值 [800.0, 497.67] · 标准差 **0.0 px** · 峰峰值 [0.0, 0.0] px
- `camera.cur_target − render_pos` 偏移标准差：[0.0, 4.5e-05, 0.0] m（刚体锁定，无平滑滞后）
- 渲染世界 y 范围：[0.7, 45.2] m · 二阶差分 RMS 0.20883 m · 单帧最大位移 1.6277 m
- 相机姿态常量：yaw 32.0° · pitch 10.5° · dist 21.672 m
- 判定（< 0.5 px 且偏移标准差 < 1 mm）：**PASS**

## 3. 输入映射与改键（真实核心回读）

| 输入 | 观测 |
|---|---|
| W 按住 0.65 s（含 6 次 auto-repeat 注入） | stick.pitch = 1；核心 attitude_target 仰角 90.0° → 75.75°（低头）；误差 14.249999999997259°；摆角 (0.0, 0.0)；重复事件被忽略 6 次；松开后 stick 回 0 |
| D 按住 0.65 s（yaw_right，stick.yaw = -1） | 先经 `_send_attitude(20°, 40°)` 置非退化目标（天顶 el=90° 方位退化不计方向）；核心目标 [20.0, 40.0] → [14.39, 31.37]，Δ=[-5.61, -8.63]（settled=True） |
| A 按住 0.65 s（yaw_left，stick.yaw = +1） | stick = {'pitch': 0.0, 'yaw': 1.0, 'roll': 0.0}；核心目标沿反方向回到 Δ=[5.13, 7.97]（A/D 符号互为反向） |
| Q 按住 0.45 s | stick.roll = 1.0；核心 roll 目标 -1.2006593922524773e-13 → 6.7499999999998135 |
| X / Z / Ctrl 按住 / 松开 | 节流阀 0.0 / 1.0 / 0.765（松手保持 0.765）→ Z 恢复 1.0 |
| 窗口失焦 focus_lost | 按住 W 时失焦 → stick {'pitch': 0.0, 'yaw': 0.0, 'roll': 0.0}（清零，无卡键） |
| 改键捕获 pitch_up → T | 成功后键位 ['T']；消息「已将「俯仰 · 抬头」绑定为 T」；冲突绑定已占用键 W 被拒绝（消息「该按键已被「俯仰 · 低头」占用」，键位保持 ['T']）；重新加载设置文件仍为 ['T']；恢复默认后为 ['S'] |
| 开关项 | 双环可见性切换有效；相机抖动开关有效；双环半径系数滑条越界输入 9.9 → 钳制 1.0；设置文件持久化 |

## 4. 3D 双环交互（真实视图坐标 + 核心回读）

- 悬停：orange → `hover=orange`；按压后 `drag=orange`；拖拽中 ring az/el = 59.1° / 90.0°
- 拖拽期间相机不变：yaw 32.00→32.00，pitch 10.50→10.50，dist 21.67→21.67（不转动视角、不改变选中）
- 松开后核心 `attitude_target.azimuth_deg = 59.0625`（UI 目标 60°）
- 蓝环：hover=blue · drag=blue · 拖到 0.62R 上方时 el=38.3°（几何预期 38.3°）→ 核心 elevation = 38.31613447366574°
- 拖回后核心目标：{'azimuth_deg': 359.99999999999994, 'elevation_deg': 90.0}

## 5. 尾焰压比模型（engine_chem_m2 · 全油门 · kerolox）

| 工况 | 环境压 Pa | 出口/环境压比 | 状态 | 长度 m | 半张角 ° | 不透明度 | 核心亮度 | 激波钻石 | 烟 |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|
| sea_level | 101325 | 0.711 | overexpanded | 3.50 | 3.6 | 0.95 | 1.00 | 3 | 0.43 |
| design_altitude | 72000 | 1.000 | design | 4.08 | 6.0 | 0.92 | 1.00 | 0 | 0.00 |
| mid_20km | 5000 | 14.400 | underexpanded | 8.61 | 24.7 | 0.55 | 0.68 | 0 | 0.00 |
| high_40km | 300 | 240.000 | underexpanded | 13.40 | 44.4 | 0.15 | 0.34 | 0 | 0.00 |
| vacuum | 0 | 10000.000 | underexpanded | 16.32 | 55.0 | 0.14 | 0.22 | 0 | 0.00 |

检查项：sea_level_overexpanded=PASS · design_regime=PASS · mid_underexpanded=PASS · length_monotonic=PASS · half_angle_monotonic=PASS · opacity_falls_in_vacuum=PASS · diamonds_only_near_sl=PASS · all_finite=PASS · throttle_scales=PASS · cutoff_hides=PASS · envelope_fades=PASS · envelope_release_decays=PASS

首飞核心实况发动机（点火后）：exit_p=72861.23403913328 Pa · ambient_p=101251.08193574764 Pa · ratio=0.72 → overexpanded · 长度 3.52 m · 钻石 3 个

推进剂配色：kerolox: core #FFF7E6 / mid #FFC46B / outer #FF8A3C (opacity 0.95) · hydrolox: core #F5FAFF / mid #D3E6FF / outer #C4DEFF (opacity 0.741) · hypergolic: core #FFF7E6 / mid #FFC46B / outer #FF8A3C (opacity 0.95) · solid: core #FFF7E6 / mid #FFC46B / outer #FF8A3C (opacity 0.95)

## 6. 几何接口检查（geometry_check v2）

```
PCWEngine geometry check (v2) · New · pcw.craft/1
parts:
  uid0 capsule_mk2        size=[2.0, 2.0, 2.9] bbox_err_mm x=0.000 y=0.000 z=0.000 top r=0.35 bottom r=1.0 tri=1056 PASS
  uid1 parachute_canister size=[0.7, 0.7, 0.35] bbox_err_mm x=0.000 y=0.000 z=0.000 top r=0.35 bottom r=0.35 tri=384 PASS
  uid2 fuel_tank_medium   size=[2.0, 2.0, 3.5] bbox_err_mm x=0.000 y=0.000 z=0.000 top r=1.0 bottom r=0.9 tri=1344 PASS
  uid3 engine_chem_m2     size=[1.8, 1.8, 2.9] bbox_err_mm x=0.000 y=0.000 z=0.000 top r=0.9 bottom r=0.16999 tri=876 PASS
interfaces:
  parachute_canister → capsule_mk2: plane z -3.5795/-3.5795 Δz=0.000mm r_up=0.35 r_low=0.35 gap=0.000mm coverage=100.0% PASS
  capsule_mk2 → fuel_tank_medium: plane z -0.6795/-0.6795 Δz=0.000mm r_up=1.0 r_low=1.0 gap=0.000mm coverage=100.0% PASS
  fuel_tank_medium → engine_chem_m2: plane z 2.8205/2.8205 Δz=0.000mm r_up=0.9 r_low=0.9 gap=0.000mm coverage=100.0% PASS
RESULT: PASS
```

## 7. 首飞遥测采样（全部来自核心帧；UI 仅做单位换算与平滑包络）

| 采样 | 墙钟 s | 坐标时 s | 离地 m | 垂速 m/s | 速度 m/s | 推力 N | 推重比 | 推进剂 kg | 级 当前/下一 | 目标 az/el ° | 姿态误差 ° | 摆角 p/y ° | 伞 | 尾焰 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|
| liftoff | 1.13 | 22.30 | 1.34 | 3.04 | 3.04 | 120760 | 1.46 | 6361 | 0/1 | 0.0 / 90.0 | 4.22 | -0.00 / -0.00 | [(1, False)] | overexpanded 0.72 |
| climb_2s | 2.28 | 23.65 | 10.04 | 9.16 | 9.16 | 120816 | 1.47 | 6299 | 0/1 | 0.0 / 90.0 | 1.95 | 0.00 / -0.00 | [(1, False)] | overexpanded 0.72 |
| climb_4s | 3.23 | 24.60 | 21.15 | 13.51 | 13.51 | 120828 | 1.48 | 6256 | 0/1 | 0.0 / 90.0 | 1.89 | -0.00 / 0.00 | [(1, False)] | overexpanded 0.72 |
| yaw_right_0.4s | 3.66 | 25.00 | 27.07 | 15.35 | 15.35 | 120834 | 1.48 | 6238 | 0/1 | 8.3 / 84.0 | 5.66 | 0.02 / 0.97 | [(1, False)] | overexpanded 0.72 |
| yaw_right_0.8s_shot | 4.17 | 25.40 | 33.73 | 17.19 | 17.19 | 120841 | 1.49 | 6219 | 0/1 | 8.3 / 78.0 | 8.72 | 0.02 / 0.98 | [(1, False)] | overexpanded 0.72 |
| release | 4.42 | 25.75 | 40.15 | 18.78 | 18.79 | 120848 | 1.49 | 6203 | 0/1 | 8.3 / 76.5 | 6.14 | 0.01 / 0.04 | [(1, False)] | overexpanded 0.72 |
| after_space2_0.9s | 5.89 | 27.25 | 66.86 | 10.95 | 11.15 | 0 | 0.00 | 6176 | 1/None | 8.3 / 76.5 | 3.17 | -0.00 / -0.00 | [(1, True)] | — |
| parachute_open | 7.28 | 28.50 | 72.61 | -1.60 | 2.57 | 0 | 0.00 | 6176 | 1/None | 8.3 / 76.5 | 2.52 | -0.00 / -0.00 | [(1, True)] | — |

## 8. 设计模式数据（全部来自核心 craft_analysis / stage_plan / catalog）

- 概要：{'massText': '8,475', 'dryText': '2,075', 'propText': '6,400', 'twrText': '1.45', 'thrustText': '130.0 kN', 'dvText': '4,002', 'factsLine': '核心 craft_analysis'}
  - 载具名称：New
  - 来源：原生包 pcw.craft/1
  - 零件数：5 件（4 件渲染）
  - 湿重：8,475 kg
  - 干重：2,075 kg
  - 推进剂：6,400 kg / 容量 6,400 kg
  - 尺寸 (X × Z × Y)：2.00 × 2.00 × 9.65 m
  - 总推力（海平面）：120.8 kN
  - 总推力（真空）：130.0 kN
  - 推重比 TWR（海平面）：1.45
  - 总 Δv（真空）：4,002 m/s
  - 数据来源：核心 craft_analysis
- 环境行：天体=Earth · 表面重力=9.820 m/s² · 海平面压强=101,325 Pa · 大气=—（核心未提供）
- 分级：第一级[pending] 动作 点火 主发动机 湿重 8,475 kg 推力 130.0 kN（真空） / 120.8 kN（海平面） Δv 4,002 m/s · 第二级[pending] 动作 关机 主发动机 / 展开降落伞 湿重 2,075 kg 推力 0 N（真空） / 0 N（海平面） Δv 0 m/s
- 部件：uid0 指令舱 Mk2 湿重 950 kg 干重 950 kg stage=0 rendered=True · uid1 伞舱 湿重 65.0 kg 干重 65.0 kg stage=1 rendered=True · uid2 储罐·中 湿重 6,820 kg 干重 420 kg stage=0 rendered=True · uid3 化学发动机 M2 湿重 560 kg 干重 560 kg stage=0 rendered=True · uid4 乘员 湿重 80.0 kg 干重 80.0 kg stage=0 rendered=False
- 选中部件：储罐·中（fuel_tank_medium，推进剂储罐，第 1 级（stage 0））质量 {'dry': '420', 'prop': '6,400', 'cap': '6,400', 'wet': '6,820', 'source': '核心 craft_analysis.parts'} 来源 `核心 craft_analysis.parts`
- 属性面板分组（读优先 schema）：基础(1 项, 展开) · 结构(3 项, 展开) · 推进(1 项, 展开) · 气动(2 项, 折叠)

## 9. 布局与兼容

- 1280×720：ok=True · narrow=1.0 · panelW=264.0 · flight rings visible=True
- 1920×1080：ok=True · narrow=0.0 · panelW=292.0 · flight rings visible=True
- 旧场景兼容：{'tried': ['rocket_first_flight.json'], 'ok': True, 'doc_format': 'scenario', 'doc_source_kind': 'scenario', 'parts_rendered': 3, 'scene_parts': 3, 'phase': 'ascent', 'load_error': '', 'qml_error': ''}

## 10. 验收检查汇总

| 检查项 | 结果 |
|---|---|
| startup_first_frame | PASS |
| qml_no_error | PASS |
| native_package_loaded | PASS |
| scene_parts_match | PASS |
| prelaunch_rings_visible | PASS |
| ring_hover_orange | PASS |
| ring_press_starts_drag | PASS |
| ring_dragging_state | PASS |
| ring_drag_does_not_orbit_camera | PASS |
| ring_drag_does_not_change_selection | PASS |
| ring_orange_release_commits_target | PASS |
| ring_hover_blue | PASS |
| ring_blue_drag_starts | PASS |
| ring_blue_drag_sets_elevation | PASS |
| ring_blue_release_commits_elevation | PASS |
| camera_orbit_drag | PASS |
| design_mode_active | PASS |
| design_overview_present | PASS |
| design_stages_from_core | PASS |
| design_rings_hidden | PASS |
| design_click_picks_part | PASS |
| design_part_selected | PASS |
| design_advanced_group_default_collapsed | PASS |
| flight_mode_restored | PASS |
| key_W_sets_pitch_stick | PASS |
| key_autorepeat_ignored | PASS |
| key_W_hold_drives_core_target | PASS |
| key_release_centers_stick | PASS |
| key_D_yaw_right_drives_core_target | PASS |
| key_A_yaw_left_reverses | PASS |
| key_Q_roll_stick | PASS |
| throttle_keys_X_Z_Ctrl | PASS |
| focus_loss_clears_held_keys | PASS |
| space_ignites_stage1 | PASS |
| plume_visible_after_ignition | PASS |
| ascent_telemetry_live | PASS |
| ascent_yaw_input_reaches_core | PASS |
| flight_camera_rigid_anchor | PASS |
| space2_cuts_engine_and_deploys_parachute | PASS |
| space2_stage_completed | PASS |
| events_stream_has_stage_events | PASS |
| reset_returns_to_standby | PASS |
| help_overlay_rows | PASS |
| settings_overlay_rows | PASS |
| rebind_capture_flow | PASS |
| rebind_conflict_rejected | PASS |
| rebind_persisted | PASS |
| rebind_reset_defaults | PASS |
| settings_switches | PASS |
| legacy_scenario_loads | PASS |
| layout_1280x720 | PASS |
| layout_1920x1080 | PASS |
| plume_sea_level_overexpanded | PASS |
| plume_design_regime | PASS |
| plume_mid_underexpanded | PASS |
| plume_length_monotonic | PASS |
| plume_half_angle_monotonic | PASS |
| plume_opacity_falls_in_vacuum | PASS |
| plume_diamonds_only_near_sl | PASS |
| plume_all_finite | PASS |
| plume_throttle_scales | PASS |
| plume_cutoff_hides | PASS |
| plume_envelope_fades | PASS |
| plume_envelope_release_decays | PASS |
| camera_synthetic_under_0_5px | PASS |
| fps_all_above_30 | PASS |
| geometry_check_pass | PASS |
| geometry_all_parts_exact | PASS |
| geometry_interfaces_sealed | PASS |

**总体：全部通过**
