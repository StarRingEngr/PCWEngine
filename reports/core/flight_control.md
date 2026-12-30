# 飞控、姿态动力学与气动验证报告（v2）

本报告对应 `crates/pcw-core/src/domain/flight_control.rs`、`domain/atmosphere.rs`、`domain/propulsion.rs` 与
`crates/pcw-core/examples/v2_probe.rs`。所有数据由 release 构建实测得到，可用下列命令复现：

```powershell
cargo run --release -p pcw-core --example v2_probe
cargo test -p pcw-core --test v2_engine -- --test-threads=1
```

默认场景 `scenarios/new_benchmark.scenario.json`（5 件原生载具，湿重 8475 kg，
`engine_chem_m2` 130 kN / 290 s / 面积比 8 / 设计高度 2800 m / 摆管 ±8°）。

## 1. 场景配置（`domains.flight_control`）

| 字段 | 值 | 说明 |
|---|---:|---|
| `enabled` | `true` | 仅启用该域的载具使用新飞控；旧场景不启用保持旧行为 |
| `allow_ground_rotation` | `false` | 默认地面锁定，`landed`/高度≤0.05 m/接触间隙≤0.05 m 不旋转 |
| `natural_frequency_rad_s` | 2.2 | 按各轴当前惯量 `Kp = I·ωₙ²` |
| `damping_ratio` | 0.9 | `Kd = 2ζωₙ·I` |
| `integral_time_constant_s` | 2.0 | 积分时间常数 `Ki = Kp/Ti`，用于抵消气动配平稳态误差；0 关闭 |
| `integral_limit_rad_s` | 0.8 | 体轴误差积分钳幅（rad·s），防止饱和/缠绕 |
| `max_target_rate_deg_s` | 15.0 | 键盘杆量推进目标四元数的最大角速率（三轴共用） |
| `attitude_error_limit_deg` | 30.0 | PD 误差角限幅，初始 30° 阶跃时防饱和 |
| `max_desired_angular_rate_deg_s` | 45.0 | 期望角速度上限（防积分饱和保护） |
| `tvc_max_gimbal_angle_deg` | 8.0 | 发动机未单独指定时的 TVC 最大摆角 |
| `tvc_max_gimbal_rate_deg_s` | 20.0 | TVC 最大摆角速率 |
| `tvc_actuator_time_constant_s` | 0.08 | TVC 作动器一阶时间常数 |
| `tvc_min_thrust_fraction` | 0.03 | 推力低于额定 3% 时 TVC 无有效权限 |
| `rcs_torque_nm` | `{x:12000, y:12000, z:4000}` | 体轴 pitch/yaw/roll RCS/反作用轮力矩上限 |
| `rcs_response_time_s` | 0.08 | RCS 一阶响应时间常数 |
| `step_ticks` | 1 | 与其它域同 tick 计算 |

> 积分项为非任务书显式字段的工程补充（默认 2.0 s / 0.8 rad·s，serde 缺省生效）；
> `02_ui_layer` 无需感知该字段，UI 只读 `Derived` 上的 `attitude_target`、`attitude_error_deg`、
> `actuators` 与 `engines[].gimbal_*`。该扩展字段与默认值已写入 `06_AIAgent_Protocol.md` 与 `12_OpenItems.md`。

### 1.1 坐标/符号约定

- 机体轴：`+X` 右（pitch 轴）、`+Y` 上（yaw 轴）、`+Z` 尾部（鼻锥为 `-Z`）。
- 姿态目标：`local_enu` 帧，`azimuth_deg` 从北向东（0=北、90=东），`elevation_deg` 从地平线向上；
  `az=0, el=90` 为当地天顶。姿态四元数 `q_body_to_frame` 把体轴向量映射到当地 ENU/惯性系。
- 误差四元数取最短弧，误差角 `attitude_error_deg ∈ [0°, 180°]`，误差向量与力矩在体轴系。
- `τ_des = Kp·e_body + Ki·∫e_body·dt − Kd·ω_body`（误差先限幅 30°；地面锁定/饱和/误差超过限幅时不积分）。
- 键盘杆量 `SendInput.pitch/yaw/roll`：`+pitch` 使目标向 `+X` 转（从 zenith 朝东/方位增大方向压低仰角），
  `+yaw` 绕 `+Y`（从 zenith 朝 180° 方位方向），`+roll` 绕 `+Z` 右手正滚转；松杆后目标保持。

## 2. 多发动机、TVC 与 RCS 权限

- 每台发动机有独立 `EngineRuntimeState`（active/摆角/摆角饱和/实际推力/质量流率/mount 位置）；
  总推力、总力矩由各发动机求和，资源按各发动机 `mdot` 从共享装配推进剂分摊扣减，不重复扣减。
- 对称双发合成测试（`v2_engine::multi_engine_thrust_sum_resource_share_and_gimbal_torque`）：
  两台 `engine_chem_m2` 安装于机体 `x=±0.8 m`、`z=4.270462 m`（相对 COM 的 `mount_z=3.2029 m`）。
  - 满油门海平面单台推力约 120.8 kN，两台合计 >230 kN；5 s 内共享推进剂质量减少 >150 kg。
  - 每台点火各发一条 `EngineIgnition`（uid 3、uid 5），`Derived.engines[]` 逐台返回 `thrust_n`（环境推力）。
  - 反对称摆角（±5°）绕 pitch 力矩相消、形成 `x=±0.8` 力偶的 yaw 力矩；同向 +5° 摆角产生绕 `-X` 的
    pitch 力矩，`r×F` 数值与解析值一致（测试断言）。
- TVC 分配：优先 pitch/yaw，由各发动机当前摆角、摆角速率（20°/s）、作动器时间常数（0.08 s）和
  推力权限（<3% 额定推力无权限）约束；roll 由 RCS/反作用轮承担。RCS/飞轮三轴独立饱和并输出
  `gimbal_saturated`/`rcs_saturated`，以及每台发动机 `gimbal_saturated`。
- 权限随推力：零推力时 TVC 不产生力矩；`stage_plan` 关机后 `Derived.thrust_n=0`、摆角权限归零。
- RCS 目前不消耗推进剂、反作用轮未单独建模（等效力矩源，见 `12_OpenItems.md`）。

## 3. 气动模型验证

- 气动相对速度扣除大气随天体自转速度；`atmosphere.aero_model="full"` 时按逐件几何计算
  参考面积、轴向阻力系数、法向力斜率与压心 CP，并在 CP 施加法向力/阻力产生绕质心力矩，
  另加随动压变化的俯仰/偏航/滚转阻尼。真空/极稀薄大气下动压趋零，力矩与阻尼趋零。
- 静稳定/失稳单测（`v2_engine::full_aero_cp_restoring_and_destabilizing_moments_and_damping`）：
  - 默认 COM 在 z=0.856、CP 在 z>COM 后方（5 km 处 CP z≈0.907 m）：带攻角时产生恢复力矩
    （`aero_torque_nm.x < -1000 N·m`），角速度向减小攻角方向变化。
  - 将发动机/尾部件移至 COM 前方令 CP 移到 COM 之前（CP z<0）：同一攻角产生失稳力矩
    （`aero_torque_nm.x > +1000 N·m`），火箭向偏离相对风方向发散，未用改常数方式掩盖。
  - 动压阻尼：同角速度下高动压/低空阻尼力矩幅值显著大于高空/低密度（>2 倍测试断言）；
    真空下气动力矩归零。
  - 降落伞：展开后 `F_d=0.5ρv²·Cd·A_canopy`（60 m²、Cd 1.4）沿相对速度反向，作用于质心（COM）；
    基准中 Stage1 开机前 1 s 垂直速度 94.18 m/s → 开伞 1 s 后 52.52 m/s。

## 4. 默认载具受控转向试验（5 km 目标 az90 / el60）

`v2_probe` 在 tick 1085（高度 5042.7 m、质量 6011.0 kg、惯量 `[24679.888, 24679.888, 3847.178] kg·m²`）
从竖直向上（az0/el90）设目标 `az=90°, el=60°, roll=0°`，随后 40 s（800 tick）连续记录。
初始 30° 误差受 `attitude_error_limit_deg=30°` 限幅，最大 gimbal 6.12°（<8°上限），
全段 `gimbal_saturated=7 tick`、`rcs_saturated=6 tick`（占 800 tick 的 0.88%/0.75%），均为初始阶跃瞬态；
末段 30–40 s 误差约 0.5–1.1°、摆角约 3.7–5.2°、无发散/翻滚，目标保持稳定。

| 时间 | 高度 (m) | 垂速 (m/s) | 水平速度 (m/s) | 姿态误差 (°) | CP z (m) | 攻角 (°) | 气动力矩 X (N·m) | gimbal pitch/yaw (°) | TVC 力矩 X (N·m) | RCS 力矩 X (N·m) | ω_x (rad/s) |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| T+01s | 5202 | 158.9 | 3.6 | 16.93 | 0.909 | -11.87 | -40682 | -3.74 / 0.00 | 28585 | 2125 | 0.159 |
| T+02s | 5362 | 159.3 | 12.8 | 12.05 | 0.911 | -13.48 | -45171 | -5.96 / 0.00 | 45535 | 171 | 0.072 |
| T+04s | 5681 | 158.1 | 33.8 | 4.05 | 0.916 | -13.99 | -46355 | -6.03 / 0.00 | 46185 | -97 | 0.059 |
| T+06s | 5996 | 155.3 | 56.5 | 1.48 | 0.921 | -11.59 | -38866 | -5.06 / 0.00 | 38922 | -291 | 0.037 |
| T+08s | 6305 | 152.1 | 78.0 | 4.76 | 0.926 | -7.66 | -26745 | -3.49 / 0.00 | 26957 | -383 | 0.020 |
| T+10s | 6608 | 149.8 | 97.1 | 6.39 | 0.931 | -3.46 | -12785 | -1.69 / 0.00 | 13080 | -409 | 0.009 |
| T+12s | 6908 | 148.8 | 113.0 | 6.90 | 0.937 | 0.30 | 1169 | 0.11 / 0.00 | -856 | -390 | 0.001 |
| T+16s | 7510 | 151.9 | 134.5 | 5.93 | 0.948 | 5.64 | 24657 | 3.13 / 0.00 | -24412 | -279 | -0.008 |
| T+20s | 8136 | 160.5 | 144.6 | 3.72 | 0.961 | 8.37 | 38956 | 4.95 / 0.00 | -38825 | -137 | -0.010 |
| T+24s | 8804 | 172.7 | 147.7 | 1.46 | 0.974 | 9.16 | 44162 | 5.60 / 0.00 | -44131 | -20 | -0.009 |
| T+26s | 9158 | 179.6 | 148.1 | 0.54 | 0.981 | 9.04 | 44167 | 5.59 / 0.00 | -44174 | 20 | -0.007 |
| T+28s | 9526 | 186.7 | 148.3 | 0.17 | 0.988 | 8.70 | 43010 | 5.43 / 0.00 | -43044 | 48 | -0.005 |
| T+30s | 9908 | 193.9 | 148.7 | 0.67 | 0.996 | 8.22 | 41100 | 5.17 / 0.00 | -41152 | 65 | -0.003 |
| T+32s | 10305 | 201.3 | 149.5 | 0.98 | 1.004 | 7.66 | 38792 | 4.87 / 0.00 | -38854 | 73 | -0.002 |
| T+34s | 10716 | 208.6 | 151.0 | 1.13 | 1.012 | 7.09 | 36371 | 4.55 / 0.00 | -36437 | 73 | -0.001 |
| T+36s | 11142 | 216.0 | 153.1 | 1.14 | 1.021 | 6.54 | 34047 | 4.24 / 0.00 | -34111 | 68 | 0.000 |
| T+40s | 12040 | 230.9 | 159.6 | 0.93 | 1.039 | 5.63 | 30178 | 3.73 / 0.00 | -30230 | 50 | 0.001 |

- 全段 `SUMMARY max_err=30.00 max_g=6.12 g_sat_ticks=7 r_sat_ticks=6`（800 tick）。
- 关注点：转向中攻角从约 -14° 过渡到 +9°；CP 随质量/姿态由 0.907 m 后移到 1.039 m，
  气动力矩约 ±12–46 kN·m，由 TVC 摆角（最高约 6°）基本对消，RCS 仅承担残余（多数时刻 <±400 N·m，
  远低于 12 kN·m 上限；初始瞬态 2125 N·m）。前 10 s 的姿态残差由积分项在 20–28 s 内压到 <1°。
- 对比：无积分 PD 在气动配平力矩下曾出现约 +14° 的稳态/慢漂移；加入 `Ti=2.0 s` 积分并钳幅后稳定收敛。

## 5. 键盘目标调整与目标保持

`v2_probe` 在 T+40 s 后发送 `SendInput{pitch:0.5, roll:0.3, throttle:1}` 1 s，再松开：

| 阶段 | target az/el/roll | target quat (w,x,y,z) |
|---|---|---|
| 松杆前 | `90.00 / 60.00 / 0.00` | `[-0.1830, 0.6830, 0.6830, -0.1830]` |
| 杆量 1 s 中 | `90.48 / 52.51 / 4.49` | `[-0.2200, 0.6959, 0.6423, -0.2343]` |
| 松杆后 1 s | `90.48 / 52.51 / 4.49`（保持） | 同上 |

- `pitch=+0.5` 持续 1 s 使仰角降低 7.49°（`max_target_rate=15°/s × 0.5 × 1 s`），`roll=+0.3`
  使滚转增加 4.49°（15°/s × 0.3 × 1 s）；松杆后目标保持不再漂移。
- 另外，`v2_engine::flight_control_ground_lock_keyboard_targets_and_validation` 验证了：
  - 地面默认锁定（目标可设、姿态误差存在，但姿态角与角速度保持不动；`allow_ground_rotation=true`
    时 RCS 可在地面转动，角度显著变化）；
  - `SetAttitudeTarget` 参数校验（elevation 超范围、frame 非 `local_enu`、未知参数等返回清晰错误）；
  - 范围外的目标/输入不破坏状态。

## v3 摆管/喷口几何与失能语义（2026-12-29）

### Derived.engines[] 新增字段

每台发动机新增（数组均为 body 轴系向量 `[x,y,z]`，单位 m / 无量纲）：

- `gimbal_pivot_local_m`：摆管枢轴，等于 `CraftAnalysis.parts[].position_m`（装配 COM 相对体轴位置；未随燃料消耗漂移的初始化值）。
- `nozzle_exit_local_m`：喷口出口位置 = `pivot + R_x(pitch)·R_y(yaw)·(0,0,size.z/2)`。
- `thrust_dir_body`：单位推力方向（静态为 `(0,0,-1)`，随 `R_x(pitch)·R_y(yaw)` 旋转）。
- `exhaust_dir_body`：`-thrust_dir_body`。
- 未点火或 `thrust_n<=0` 时上述几何字段返回零摆角静态值（`pivot` 仍为当前 COM 相对安装位置，喷口为
  `pivot+(0,0,hz)`，方向 `(0,0,-1)`/`(0,0,1)`），不产生摆管力矩；原 `gimbal_pitch_deg/gimbal_yaw_deg`
  保留原始指令角。
- `propulsion::gimbal_dir` 为飞控与 Derived 共用唯一旋转实现，顺序 `R_x(pitch)·R_y(yaw)`；
  `flight_control.rs` 已改为复用，避免方向不一致。

### 恒定摆角理论 vs 仿真（`v3_gimbal_probe`，release）

条件：基准载具在 2000 m 高度，`flight_control.enabled=false`、`aero_model="legacy"`（排除气动力矩干扰），
满油门 2 s 后设 `gimbal_pitch_deg=+5°`、`gimbal_yaw_deg=0°`，清零角速度后推进 1 tick（dt=0.05 s）：

| 量 | 实测值 |
|---|---|
| 当前惯量对角 (kg·m²) | `[28054.4851, 28054.4851, 5431.8409]` |
| 摆管枢轴 (m) | `[0, 0, 3.4167526]` |
| 喷口出口 (m) | `[0, -0.12637583, 4.86123489]`；理论值完全相同，误差 `0.0` |
| 推力方向 / 理论 | `[0, 0.087155743, -0.99619470]` / 误差 `0.0`（+5° pitch 使推力向 +Y 偏转） |
| 排气方向 | `[0, -0.087155743, 0.99619470]`；`exhaust + thrust` 误差 `0.0` |
| 喷口长度 | `1.4500000 m` |
| 单发推力 (N) | `122735.2406` |
| 理论力矩 `r×F` (N·m) | `[-36549.2793, 0, 0]`（-X 方向；右手定则与 +5° pitch 一致） |
| 实测 Δω (rad/s) | `[-0.065138689, 0, 0]` |
| 理论 `I⁻¹·τ·dt` (rad/s) | `[-0.065139815, 0, 0]` |
| 误差范数 (rad/s) | `1.126e-6`（<0.002%；来自本 tick 推进剂消耗导致 COM/枢轴微移 5.9e-5 m 与积分步进） |

零推力/未点火对照：关油门 2 s 至 `thrust_n=0` 后仍把运行时发动机状态 `gimbal_pitch_deg` 设为 +5°，
清零角速度再推进 1 tick：`thrust_n=0`、`thrust_dir_body=(0,0,-1)`、`exhaust_dir_body=(0,0,1)`、
`nozzle=(0,0,pivot_z+1.45)`，角速度仍为 `[0,0,0]`，无摆管力矩。`benchmark` 另验证初始化未点火时
几何与 `CraftAnalysis.parts[]` 一致（49/49 checks 通过，其中新增 3 项 v3 检查）。

### 失能、地面锁定与伞卸载

- `crashed` 或 `structure_failed` 实体：`Derived.control_authority=false`；飞控误差/积分/摆角/RCS 输出归零
  且不施加 TVC/RCS 力矩；推进域门控关闭（后续油门/点火命令推力仍为 0）；残骸继承 `crashed` 与
  `structure_failed` tag，无飞控/推进状态。
- rigid 地面模式下 `ground_locked = launch_clamp`（物理夹具）；`allow_ground_rotation` 仅保留给 legacy
  地面锁定语义（旧场景不变）。v2 地面锁定测试仍通过（其场景为 legacy）。
- rigid 模式伞阻力在 `landed || in_ground_contact || launch_clamp` 时卸载；`Derived.parachutes[].loaded`
  返回 `deployed && !grounded`；触地前 loaded=true、触地后 false（实测见 `ground_collision.md`）。
- 基准 30 s 飞行实测：v3 30 s 高度 1835.42 m、垂速 108.48 m/s（v2 1833.30 m），差异来自发射台压紧按
  推力释放的 1 tick 离散延迟与真实接触释放，未改物理常数；飞控最大误差/摆角等 800 tick 曲线与上表一致。


## 6. 测试清单

`crates/pcw-core/tests/v2_engine.rs`（11 项全过，release/debug 均通过）：

1. `catalog_native_defs_and_property_schema`
2. `craft_analysis_parts_stages_environment_and_derived_init`
3. `nozzle_thermodynamic_table_and_design_altitude`
4. `stage_plan_state_machine_events_and_chute_drag`
5. `stage_plan_jettison_is_skipped_with_explicit_event`
6. `legacy_scenario_keeps_old_behaviour_and_clear_errors`
7. `multi_engine_thrust_sum_resource_share_and_gimbal_torque`
8. `stage_plan_independent_engines_start_only_ignited_engine`
9. `full_aero_cp_restoring_and_destabilizing_moments_and_damping`
10. `flight_control_ground_lock_keyboard_targets_and_validation`
11. `flight_control_tracks_and_holds_target_with_tvc_and_rcs`

v3 新增 `crates/pcw-core/tests/v3_engine.rs`（12 项全过，release/debug），覆盖 7 类地面场景、gimbal 几何/力矩、craft-serve 全操作/错误码/50 件性能与 legacy 确定性；
协议层 `v2_shared_contract_protocol_and_recording_replay` 另覆盖 `Query::Capabilities`、目录 schema、
`CraftAnalysis`、`StagePlan`、`Derived` 新字段、新命令/事件与录制回放哈希一致性。

<!-- v4-core-report:begin -->

# v4 核心飞控/气动补充实测（`mvp_v4`）

- 画面/数据来源：`tools/pcwformats/mvp_v4_report.py` 真实 headless 运行，详细数据见 `reports/core/mvp_v4.json`；默认三件套 fill=0.55（TWR≈1.20，避免用不物理的默认满载 TWR 0.73 硬起飞）。
- 30 s：高度 1246.77 m（增益 1243.42 m），速度 94.93 m/s（垂向 92.45 m/s）；质量 7755.18 → 5905.91 kg；COM y -3.133602 → -3.112811 m（随推进剂消耗实时更新）。
- 姿态跟踪：最大误差 2.6553°，8° 倾斜后最大 1.0558°；最大 gimbal pitch 0.0000° / yaw 0.3692°，饱和=False。
- 力矩：最大 |RCS torque| = [4.2570746736631425e-12, 45.11048516335293, 3.795561255304067e-12] N·m（反作用轮上限 600/600/300 N·m 限制）；最大 |TVC torque| = [1.0285304506741585e-11, 1538.853614046175, 0.0] N·m；pivot 到瞬时质心力臂 3.1278 m；满 8° 摆管理论真空 81652.37 N·m / 海平面 39735.61 N·m。
- Stage 0 事件：`{'causal_parent': None, 'data': {'actions': [{'label': '点火 主发动机', 'parts': [2], 'type': 'ignite_engines'}], 'name': '第一级', 'skipped_actions': 0, 'stage': 0}, 'entity': 1, 'id': 1, 'kind': 'StageActivated', 'message': "stage 0 '第一级' activated", 'source': 'stage', 'tick': 5}`；点火：`{'causal_parent': None, 'data': {'ambient_pressure_pa': 101285.11681695185, 'chamber_pressure_pa': 1896361.676485673, 'engine': 'Kerolox-L', 'exit_pressure_pa': 9024.838442193433, 'kind': 'chemical', 'mdot_kg_s': 39.065671660251425, 'thrust_n': 22315.00436668306, 'uid': 2}, 'entity': 1, 'id': 3, 'kind': 'EngineIgnition', 'message': 'Kerolox-L ignition', 'source': 'propulsion', 'tick': 7}`；重复激活新增事件数 0；最终 `control_authority`=True。
