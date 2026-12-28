# PCWEngine 精度验收自主测试报告

- 报告版本：`PCWVerificationReport/1`
- 核心版本：`pcw-core 0.1.0`
- 平台：`windows/x86_64`
- 生成时间：2026-12-28 10:11:48 UTC（unix 1798452708）
- 汇总：**8/8 项通过**，AI 自测全部通过；阈值均为**草案**，最终通过标准**待人工签核**

> 说明：本报告由 AI 执行系统按 `10_Verification.md` 自动运行生成。所有阈值来自草案数值，未经过人工签核（见 10 / 12 文档）。

## 汇总表

| # | 基准 | 指标 | 实测值 | 单位 | 判定条件（草案阈值） | 结果 |
|---|------|------|--------|------|----------------------|------|
| B1 1 | 轨道传播 24h | `position_error / orbital_radius` | 7.454445e-8 | ratio | < 0.010000 | PASS（AI 自测通过） |
| B2 2 | 再入弹道落点偏差 | `landing_range_deviation / reference_range` | 2.271415e-5 | ratio | < 0.050000 | PASS（AI 自测通过） |
| B3 3 | 能量/质量守恒 | `max(energy_rel_err, mass_rel_err, rocket_eq_dv_rel_err)` | 1.112741e-4 | ratio | < 0.001000 | PASS（AI 自测通过） |
| B4 4 | 参考系切换连续性 | `max_frame_continuity_error` | 0.000000 | m | <= 1.000000e-5 | PASS（AI 自测通过） |
| B5 5 | 相对论速度上限 v < c | `max_observed_speed / c` | 1.000000 | ratio | < 1.000000 | PASS（AI 自测通过） |
| B6 6 | 固定步长（加速下步长序列不变、不丢步） | `step_sequence_mismatch_count` | 0.000000 | count | == 0.000000 | PASS（AI 自测通过） |
| B7 7 | 回放确定性（哈希一致） | `replay_mismatch_count` | 0.000000 | count | == 0.000000 | PASS（AI 自测通过） |
| B8 8 | 4GB 内存预算 | `peak_working_set` | 204.988281 | MiB | <= 4096.000000 | PASS（AI 自测通过） |

## 逐项明细

### B1 轨道传播 24h（1）

- 指标：`position_error / orbital_radius` = 7.454445e-8 ratio
- 判定：7.454445e-8 < 0.010000 → **PASS（AI 自测通过）**
- 阈值状态：draft — pending human sign-off (10_Verification)
- 耗时：5.1 ms
- 细节：

```json
{
  "dt_core_s": 10.0,
  "error_m": 0.5047404656885899,
  "measured_position_m": [
    -5891757.256052024,
    -3336710.5575429685,
    0.0
  ],
  "note": "reference: analytic Kepler two-body propagation",
  "orbital_radius_m": 6771000.0,
  "reference_position_m": [
    -5891757.510606599,
    -3336710.1216933317,
    -0.0
  ],
  "ticks": 8640,
  "velocity_error_m_s": 0.000571008941004456
}
```

### B2 再入弹道落点偏差（2）

- 指标：`landing_range_deviation / reference_range` = 2.271415e-5 ratio
- 判定：2.271415e-5 < 0.050000 → **PASS（AI 自测通过）**
- 阈值状态：draft — pending human sign-off (10_Verification)
- 耗时：29.5 ms
- 细节：

```json
{
  "ballistic_coefficient_kg_m2": 300.0,
  "core_flight_time_s": 494.96000000000004,
  "core_impact_position_m": [
    6037838.478731999,
    2033260.3140629227,
    0.0
  ],
  "core_impact_speed_m_s": 70.60096098289465,
  "core_range_km": 2069.4607397618684,
  "deviation_km": 0.04700711881904863,
  "dt_core_s": 0.02,
  "reference_flight_time_s": 494.7938304901798,
  "reference_impact_position_m": [
    6037823.476572804,
    2033304.8629623384,
    0.0
  ],
  "reference_integrator": "DOPRI5 rtol=1e-11 atol=1e-9",
  "reference_range_km": 2069.507746880687,
  "reference_steps": 1985
}
```

### B3 能量/质量守恒（3）

- 指标：`max(energy_rel_err, mass_rel_err, rocket_eq_dv_rel_err)` = 1.112741e-4 ratio
- 判定：1.112741e-4 < 0.001000 → **PASS（AI 自测通过）**
- 阈值状态：draft — pending human sign-off (10_Verification)
- 耗时：4.7 ms
- 细节：

```json
{
  "burn_time_s": 20.0,
  "dt_core_mass_s": 0.01,
  "dv_rel_err": 0.0001112741274972187,
  "dv_rocket_equation_m_s": 1481.9336477401334,
  "dv_simulated_m_s": 1482.0985486137945,
  "energy_final_j_per_kg": -22777168.108236093,
  "energy_initial_j_per_kg": -22777168.102857143,
  "energy_rel_err": 2.36155362376446e-10,
  "mass_rel_err": 3.109141196944165e-14,
  "orbit_ticks": 8640,
  "propellant_burned_kg": 354.683900166247,
  "propellant_expected_kg": 354.68390016623596,
  "rocket_mass_final_kg": 645.316099833753,
  "rocket_mass_initial_kg": 1000.0
}
```

### B4 参考系切换连续性（4）

- 指标：`max_frame_continuity_error` = 0.000000 m
- 判定：0.000000 <= 1.000000e-5 → **PASS（AI 自测通过）**
- 阈值状态：draft — pending human sign-off (10_Verification)
- 耗时：0.1 ms
- 细节：

```json
{
  "continuity_error_m": 0.0,
  "continuity_error_m_s": 0.0,
  "entity_frame_after": 2,
  "from_frame": "Earth",
  "state_finite": true,
  "switch_tick": 19,
  "threshold_note": "position continuity <= 1e-5 m and velocity continuity <= 1e-9 m/s (draft); no jump allowed",
  "to_frame": "Moon"
}
```

### B5 相对论速度上限 v < c（5）

- 指标：`max_observed_speed / c` = 1.000000 ratio
- 判定：1.000000 < 1.000000 → **PASS（AI 自测通过）**
- 阈值状态：draft — pending human sign-off (10_Verification)
- 耗时：0.9 ms
- 细节：

```json
{
  "c_limit_target_over_c": 0.9999999999989999,
  "final_speed_over_c": 0.9999999999989999,
  "max_observed_over_c": 0.9999999999990001,
  "note": "v < c hard clamp applies in both single-player and multiplayer modes",
  "reached_clamp_region": true,
  "speed_after_first_clamp_over_c": 0.9999999999989999,
  "speed_before_clamp_over_c": 1.5,
  "speed_clamped_events": 401
}
```

### B6 固定步长（加速下步长序列不变、不丢步）（6）

- 指标：`step_sequence_mismatch_count` = 0.000000 count
- 判定：0.000000 == 0.000000 → **PASS（AI 自测通过）**
- 阈值状态：draft — pending human sign-off (10_Verification)
- 耗时：4.8 ms
- 细节：

```json
{
  "a_domain_steps": {
    "orbit": 2000,
    "propulsion": 2000,
    "thermal": 666
  },
  "a_dropped_ticks": 0,
  "a_executed_ticks": 2000,
  "a_state_hash": "135bbc3bbfa1ad8d",
  "a_step_digest": "2b7376f09fd7f80e",
  "a_time_scale": 1.0,
  "b_budget_overruns": 2000,
  "b_domain_steps": {
    "orbit": 2000,
    "propulsion": 2000,
    "thermal": 666
  },
  "b_dropped_ticks": 0,
  "b_effective_time_scale": 0.001,
  "b_executed_ticks": 2000,
  "b_requested_time_scale": 1000.0,
  "b_state_hash": "135bbc3bbfa1ad8d",
  "b_step_digest": "2b7376f09fd7f80e",
  "mismatches": [],
  "ticks": 2000
}
```

### B7 回放确定性（哈希一致）（7）

- 指标：`replay_mismatch_count` = 0.000000 count
- 判定：0.000000 == 0.000000 → **PASS（AI 自测通过）**
- 阈值状态：draft — pending human sign-off (10_Verification)
- 耗时：113.8 ms
- 细节：

```json
{
  "checkpoints": 5001,
  "failures": [],
  "recorded_commands": 4,
  "recording_final_events_hash": "d725ee035d021218",
  "recording_final_hash": "64a0723e4f392dcd",
  "replay1": {
    "checkpoints_compared": 5001,
    "commands_applied": 4,
    "final_events_hash": "d725ee035d021218",
    "final_state_hash": "64a0723e4f392dcd",
    "mismatches": [],
    "ok": true
  },
  "replay2": {
    "final_events_hash": "d725ee035d021218",
    "final_state_hash": "64a0723e4f392dcd",
    "ok": true
  },
  "total_ticks": 5000
}
```

### B8 4GB 内存预算（8）

- 指标：`peak_working_set` = 204.988281 MiB
- 判定：204.988281 <= 4096.000000 → **PASS（AI 自测通过）**
- 阈值状态：draft — pending human sign-off (10_Verification)
- 耗时：1075.7 ms
- 细节：

```json
{
  "assembled_parts": 3000,
  "dt_core_s": 2.0,
  "entities": 1000,
  "history_max_frames": 24,
  "history_retained_frames": 24,
  "peak_working_set_measurement": "GetProcessMemoryInfo.PeakWorkingSetSize",
  "peak_working_set_mib": 204.98828125,
  "recording_checkpoints": 11,
  "ticks": 1000,
  "wall_seconds": 1.0756719
}
```

## 备注

- Thresholds are draft values from 10_Verification.md and require human sign-off.
- Standard library only (Rust); deterministic single-threaded fixed-order reduction.
- B8 peak working set measured for the whole verification process on this machine.

## 人工签核

- [ ] 确认 1–8 项阈值与通过标准（当前为草案）
- [ ] 确认渲染/表现层验收（不在本报告范围，见 07）
- 签核人：__________    日期：__________
