# JNO 语料覆盖度报告（只读扫描）

- 源目录：`C:\Users\Administrator\AppData\LocalLow\Jundroo\SimpleRockets 2\UserData\CraftDesigns`
- 文件总数：**205**；解析/编译成功：**205**；失败：**0**
- 零件总数：**13659**；映射到原生功能零件：**5004**；占位/通用 `truss`：**8655**
- partType 种类：**69**（支持功能类 15 种，占位 54 种）

## xmlVersion 分布

| xmlVersion | 文件数 | 零件数 |
|---|---:|---:|
| 12 | 8 | 553 |
| 14 | 4 | 61 |
| 15 | 188 | 12830 |
| 2 | 2 | 61 |
| 4 | 1 | 138 |
| 8 | 2 | 16 |

## partType 出现次数 Top 30

| partType | 文件数 | 出现次数 | 原生 def | 支持 | 说明 |
|---|---:|---:|---|---|---|
| `Fuselage1` | 177 | 4152 | `fuel_tank_medium` | 是 | 原生功能映射 |
| `Strut1` | 76 | 2775 | `truss` | 否（占位） | staging / structural mechanism not simulated |
| `Wing1` | 55 | 779 | `truss` | 否（占位） | aerodynamic surface simulation not implemented |
| `Fin1` | 57 | 567 | `truss` | 否（占位） | aerodynamic surface simulation not implemented |
| `RocketEngine1` | 108 | 423 | `engine_chem_m2` | 是 | 原生功能映射 |
| `HingeRotator1` | 37 | 420 | `truss` | 否（占位） | articulated / rotating mechanism not simulated |
| `CargoBay1` | 51 | 406 | `truss` | 否（占位） | staging / structural mechanism not simulated |
| `NoseCone1` | 99 | 349 | `truss` | 否（占位） | aerodynamic surface simulation not implemented |
| `Inlet1` | 48 | 279 | `truss` | 否（占位） | air-breathing jet propulsion not simulated |
| `Label1` | 29 | 241 | `truss` | 否（占位） | power / lighting / display subsystem not simulated |
| `RCSNozzle1` | 17 | 228 | `truss` | 否（占位） | reaction control thrusters not simulated |
| `Rotator1` | 42 | 214 | `truss` | 否（占位） | articulated / rotating mechanism not simulated |
| `RoverWheel1` | 36 | 195 | `truss` | 否（占位） | ground locomotion / landing gear simulation not implemented |
| `DetacherSide1` | 26 | 194 | `truss` | 否（占位） | staging / structural mechanism not simulated |
| `CommandDisc1` | 140 | 177 | `capsule_mk2` | 是 | 原生功能映射 |
| `Generator1` | 61 | 159 | `truss` | 否（占位） | power / lighting / display subsystem not simulated |
| `Ball1` | 15 | 158 | `truss` | 否（占位） | staging / structural mechanism not simulated |
| `Detacher1` | 57 | 144 | `truss` | 否（占位） | staging / structural mechanism not simulated |
| `LandingGear1` | 41 | 124 | `truss` | 否（占位） | ground locomotion / landing gear simulation not implemented |
| `StructuralPanel1` | 14 | 109 | `truss` | 否（占位） | staging / structural mechanism not simulated |
| `BeaconLight1` | 24 | 88 | `truss` | 否（占位） | power / lighting / display subsystem not simulated |
| `Light1` | 30 | 88 | `truss` | 否（占位） | power / lighting / display subsystem not simulated |
| `Eva` | 47 | 86 | `crew_member` | 是 | 原生功能映射 |
| `Shock1` | 17 | 81 | `truss` | 否（占位） | ground locomotion / landing gear simulation not implemented |
| `SolarPanel1` | 14 | 80 | `truss` | 否（占位） | power / lighting / display subsystem not simulated |
| `CrewCompartment` | 20 | 75 | `truss` | 否（占位） | internal crew furniture not simulated (crew mass belongs to crew_member) |
| `ElectricMotor2` | 29 | 75 | `truss` | 否（占位） | articulated / rotating mechanism not simulated |
| `DockingPort1` | 30 | 72 | `truss` | 否（占位） | staging / structural mechanism not simulated |
| `PropellerAssembly1` | 29 | 70 | `truss` | 否（占位） | articulated / rotating mechanism not simulated |
| `RCSNozzle2` | 13 | 66 | `truss` | 否（占位） | reaction control thrusters not simulated |

## 未支持/占位零件类型

| partType | 出现次数 | 原因 |
|---|---:|---|
| `Strut1` | 2775 | staging / structural mechanism not simulated |
| `Wing1` | 779 | aerodynamic surface simulation not implemented |
| `Fin1` | 567 | aerodynamic surface simulation not implemented |
| `HingeRotator1` | 420 | articulated / rotating mechanism not simulated |
| `CargoBay1` | 406 | staging / structural mechanism not simulated |
| `NoseCone1` | 349 | aerodynamic surface simulation not implemented |
| `Inlet1` | 279 | air-breathing jet propulsion not simulated |
| `Label1` | 241 | power / lighting / display subsystem not simulated |
| `RCSNozzle1` | 228 | reaction control thrusters not simulated |
| `Rotator1` | 214 | articulated / rotating mechanism not simulated |
| `RoverWheel1` | 195 | ground locomotion / landing gear simulation not implemented |
| `DetacherSide1` | 194 | staging / structural mechanism not simulated |
| `Generator1` | 159 | power / lighting / display subsystem not simulated |
| `Ball1` | 158 | staging / structural mechanism not simulated |
| `Detacher1` | 144 | staging / structural mechanism not simulated |
| `LandingGear1` | 124 | ground locomotion / landing gear simulation not implemented |
| `StructuralPanel1` | 109 | staging / structural mechanism not simulated |
| `BeaconLight1` | 88 | power / lighting / display subsystem not simulated |
| `Light1` | 88 | power / lighting / display subsystem not simulated |
| `Shock1` | 81 | ground locomotion / landing gear simulation not implemented |
| `SolarPanel1` | 80 | power / lighting / display subsystem not simulated |
| `CrewCompartment` | 75 | internal crew furniture not simulated (crew mass belongs to crew_member) |
| `ElectricMotor2` | 75 | articulated / rotating mechanism not simulated |
| `DockingPort1` | 72 | staging / structural mechanism not simulated |
| `PropellerAssembly1` | 70 | articulated / rotating mechanism not simulated |
| `RCSNozzle2` | 66 | reaction control thrusters not simulated |
| `SolarPanelArray` | 62 | power / lighting / display subsystem not simulated |
| `JetEngine1` | 56 | air-breathing jet propulsion not simulated |
| `Piston1` | 47 | articulated / rotating mechanism not simulated |
| `FuelAdapter1` | 46 | staging / structural mechanism not simulated |
| `LandingLeg4` | 46 | ground locomotion / landing gear simulation not implemented |
| `Mfd1` | 39 | power / lighting / display subsystem not simulated |
| `Block1` | 36 | staging / structural mechanism not simulated |
| `EvaChair1` | 29 | internal crew furniture not simulated (crew mass belongs to crew_member) |
| `ElectricMotor1` | 28 | articulated / rotating mechanism not simulated |
| `Camera1` | 26 | power / lighting / display subsystem not simulated |
| `ToggleSwitch1` | 25 | power / lighting / display subsystem not simulated |
| `FairingBase1` | 24 | staging / structural mechanism not simulated |
| `2A42` | 21 | weapon part not supported |
| `Package` | 19 | staging / structural mechanism not simulated |
| `Gyroscope1` | 18 | attitude-control hardware not simulated (built-in stabilisation only) |
| `HeatShield1` | 15 | thermal protection hardware not simulated |
| `Fairing1` | 14 | staging / structural mechanism not simulated |
| `Gauge1` | 12 | part type not in the supported native catalog |
| `GaugeBase1` | 12 | part type not in the supported native catalog |
| `CockpitCanopy1` | 10 | part type not in the supported native catalog |
| `FairingNoseCone1` | 9 | aerodynamic surface simulation not implemented |
| `Generator2` | 7 | power / lighting / display subsystem not simulated |
| `RotatingNoseCone1` | 5 | aerodynamic surface simulation not implemented |
| `FAB-500 M-62` | 4 | weapon part not supported |
| `LandingLeg1` | 3 | ground locomotion / landing gear simulation not implemented |
| `LandingLeg3` | 3 | ground locomotion / landing gear simulation not implemented |
| `OFAB-100-120` | 2 | weapon part not supported |
| `FAB-500 M-54` | 1 | weapon part not supported |

## 每文件 warnings 汇总

- warning 总数（按 code 聚合）：{"body_mass_inconsistent": 212, "connection_cycle_or_redundant_edge": 60, "crew_member_passive": 50, "disconnected_component": 24, "duplicate_part_child_type": 1009, "engine_performance_estimated": 117, "multi_body_merged": 156, "parachute_passive": 24, "part_rotation_not_simulated": 186, "part_without_body": 15, "propellant_in_unsupported_part_dropped": 512, "staging_not_simulated": 125, "unsupported_part_type": 1234}

| 文件 | 零件 | 支持 | 占位 | warnings 数 | warning codes |
|---|---:|---:|---:|---:|---|
| `0011 The chiar can move.xml` | 10 | 2 | 8 | 10 | crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `0011 miss-1.xml` | 16 | 3 | 13 | 10 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `0011 miss-2-other-air-small.xml` | 13 | 4 | 9 | 7 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `0011 miss-2-other-air.xml` | 22 | 9 | 13 | 7 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `0011 miss-2-other-s-75.xml` | 13 | 4 | 9 | 7 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `0011 miss-2-other-s300.xml` | 23 | 9 | 14 | 13 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `0011 miss-2-other-s75-soid.xml` | 17 | 8 | 9 | 7 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `0011 miss-2-other.xml` | 38 | 15 | 23 | 12 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `0011 miss-2.xml` | 3 | 2 | 1 | 4 | body_mass_inconsistent, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `0011 miss-3.xml` | 14 | 3 | 11 | 10 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `0011-Loitering Munition 1-2.xml` | 19 | 7 | 12 | 10 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `0011-Loitering Munition 1.xml` | 20 | 8 | 12 | 10 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `003s-200.xml` | 16 | 4 | 12 | 8 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `01.xml` | 3 | 3 | 0 | 3 | duplicate_part_child_type, engine_performance_estimated, staging_not_simulated |
| `02.xml` | 58 | 8 | 50 | 9 | duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `04a.xml` | 129 | 42 | 87 | 25 | body_mass_inconsistent, connection_cycle_or_redundant_edge, crew_member_passive, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `04b.xml` | 138 | 1 | 137 | 5 | multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `05.xml` | 8 | 5 | 3 | 5 | engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `06.xml` | 8 | 4 | 4 | 8 | engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `07.xml` | 138 | 1 | 137 | 6 | duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `08.xml` | 104 | 41 | 63 | 22 | connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Debris.xml` | 12 | 3 | 9 | 12 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `Droo BC Mark V landship.xml` | 343 | 153 | 190 | 12 | connection_cycle_or_redundant_edge, disconnected_component, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `Droo BC-1.xml` | 47 | 1 | 46 | 26 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `Droo BC-2.xml` | 86 | 16 | 70 | 37 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo BJ A-10C Warthog.xml` | 660 | 560 | 100 | 27 | connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo BJ A-260 Unicorn.xml` | 253 | 111 | 142 | 72 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo BJ AC-5 gun.xml` | 88 | 42 | 46 | 22 | connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo BJ Horten ho 229.xml` | 358 | 311 | 47 | 18 | connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo BJ JRM Mars  Hawaii Mars.xml` | 359 | 260 | 99 | 48 | connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Droo BJ Merso's ARM-002+boom.xml` | 197 | 108 | 89 | 20 | connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo BJ Merso's ARM-002.xml` | 194 | 107 | 87 | 16 | connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Droo BJ Merso+boom-auto.xml` | 196 | 109 | 87 | 18 | connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo BJ UAV.xml` | 58 | 21 | 37 | 12 | engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo BT Lechita AC-4 gun.xml` | 353 | 102 | 251 | 38 | connection_cycle_or_redundant_edge, disconnected_component, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo BT Lechita Seal v2.xml` | 267 | 102 | 165 | 18 | connection_cycle_or_redundant_edge, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Droo BT Type-011.xml` | 693 | 286 | 407 | 95 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo BT USS - INDEPENDENCE.xml` | 212 | 203 | 9 | 7 | connection_cycle_or_redundant_edge, engine_performance_estimated, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `Droo BT torpedo destroyer.xml` | 147 | 37 | 110 | 28 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Droo plane F-177 Classified gun.xml` | 413 | 13 | 400 | 29 | connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Droo plane F-177 Classified.xml` | 411 | 13 | 398 | 28 | connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Droo plane MFD HUD Mk.1.xml` | 28 | 11 | 17 | 23 | crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo plane cys-1.xml` | 24 | 9 | 15 | 16 | duplicate_part_child_type, engine_performance_estimated, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo plane cys-SR.xml` | 39 | 13 | 26 | 20 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo plane fast-1.xml` | 29 | 11 | 18 | 19 | crew_member_passive, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo plane ysj-1.xml` | 28 | 3 | 25 | 19 | crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo plane-hzj-1.xml` | 18 | 11 | 7 | 14 | body_mass_inconsistent, crew_member_passive, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo-Car-1.xml` | 26 | 8 | 18 | 17 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `Droo-Rescue-Ground-1.xml` | 135 | 3 | 132 | 36 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Droo-Rescue-Ground-2.xml` | 82 | 7 | 75 | 21 | connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `Droo-Rescue-Ground-3.xml` | 27 | 2 | 25 | 8 | connection_cycle_or_redundant_edge, crew_member_passive, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `Droo-Rescue-Ground-4.xml` | 55 | 5 | 50 | 18 | crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Droo-Rescue-Ground-5.xml` | 114 | 26 | 88 | 18 | connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `Droo-Rescue-Ground-6.xml` | 175 | 58 | 117 | 92 | body_mass_inconsistent, connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Droo-Rescue-Orbit-1.xml` | 38 | 12 | 26 | 15 | body_mass_inconsistent, crew_member_passive, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, unsupported_part_type |
| `Droo-Rescue-Orbit-2.xml` | 23 | 9 | 14 | 14 | body_mass_inconsistent, crew_member_passive, duplicate_part_child_type, multi_body_merged, parachute_passive, part_rotation_not_simulated, unsupported_part_type |
| `Droo-Rescue-Orbit-3.xml` | 41 | 25 | 16 | 14 | body_mass_inconsistent, connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `Droo-r1.xml` | 98 | 3 | 95 | 39 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Droplet.xml` | 100 | 100 | 0 | 5 | body_mass_inconsistent, connection_cycle_or_redundant_edge, engine_performance_estimated, part_rotation_not_simulated, staging_not_simulated |
| `Dy00001.xml` | 53 | 22 | 31 | 16 | engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `H-2-g.xml` | 12 | 2 | 10 | 8 | body_mass_inconsistent, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `H-2.xml` | 24 | 6 | 18 | 19 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `LM0001.xml` | 50 | 28 | 22 | 16 | engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Luna-Rescue-Ground-1.xml` | 45 | 16 | 29 | 15 | body_mass_inconsistent, crew_member_passive, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Luna-Rescue-Ground-2.xml` | 58 | 23 | 35 | 18 | crew_member_passive, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Luna-Rescue-Ground-3.xml` | 50 | 26 | 24 | 18 | body_mass_inconsistent, connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `Luna-Rescue-Orbit-1.xml` | 25 | 16 | 9 | 11 | body_mass_inconsistent, crew_member_passive, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `Luna-Rescue-Orbit-2.xml` | 23 | 7 | 16 | 13 | body_mass_inconsistent, crew_member_passive, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Luna-Rescue-Orbit-3.xml` | 29 | 13 | 16 | 11 | body_mass_inconsistent, crew_member_passive, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, unsupported_part_type |
| `MK14 Ejection Seat.xml` | 327 | 300 | 27 | 32 | body_mass_inconsistent, connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `New Career Stock Payloads.xml` | 182 | 13 | 169 | 87 | body_mass_inconsistent, connection_cycle_or_redundant_edge, disconnected_component, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Orbital Nav Display V2.xml` | 4 | 1 | 3 | 5 | body_mass_inconsistent, part_rotation_not_simulated, unsupported_part_type |
| `Payload-Package-A1.xml` | 2 | 1 | 1 | 5 | body_mass_inconsistent, disconnected_component, part_rotation_not_simulated, part_without_body, unsupported_part_type |
| `Payload-Package-A2.xml` | 2 | 1 | 1 | 4 | body_mass_inconsistent, disconnected_component, part_without_body, unsupported_part_type |
| `Payload-Package-A3.xml` | 2 | 1 | 1 | 4 | body_mass_inconsistent, disconnected_component, part_without_body, unsupported_part_type |
| `Payload-Package-A4.xml` | 2 | 1 | 1 | 4 | body_mass_inconsistent, disconnected_component, part_without_body, unsupported_part_type |
| `Payload-Package-A5.xml` | 2 | 1 | 1 | 4 | body_mass_inconsistent, disconnected_component, part_without_body, unsupported_part_type |
| `Payload-Package-A6.xml` | 2 | 1 | 1 | 4 | body_mass_inconsistent, disconnected_component, part_without_body, unsupported_part_type |
| `Payload-Package-A7.xml` | 2 | 1 | 1 | 5 | body_mass_inconsistent, disconnected_component, part_rotation_not_simulated, part_without_body, unsupported_part_type |
| `Payload-Package-A8.xml` | 2 | 1 | 1 | 4 | body_mass_inconsistent, disconnected_component, part_without_body, unsupported_part_type |
| `Payload-Package-A9.xml` | 2 | 1 | 1 | 4 | body_mass_inconsistent, disconnected_component, part_without_body, unsupported_part_type |
| `Payload-Package-B1.xml` | 2 | 1 | 1 | 4 | body_mass_inconsistent, disconnected_component, part_without_body, unsupported_part_type |
| `Payload-Package-B2.xml` | 2 | 1 | 1 | 4 | body_mass_inconsistent, disconnected_component, part_without_body, unsupported_part_type |
| `Payload-Package-B3.xml` | 2 | 1 | 1 | 4 | body_mass_inconsistent, disconnected_component, part_without_body, unsupported_part_type |
| `Payload-Package-Fragile.xml` | 2 | 1 | 1 | 5 | body_mass_inconsistent, disconnected_component, part_without_body, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Payload-Package-Supplies.xml` | 2 | 1 | 1 | 4 | body_mass_inconsistent, disconnected_component, part_without_body, unsupported_part_type |
| `Payload-Package-Vehicle.xml` | 2 | 1 | 1 | 4 | body_mass_inconsistent, disconnected_component, part_without_body, unsupported_part_type |
| `SRE-C-2.xml` | 22 | 3 | 19 | 18 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `SRE-C-2moon.xml` | 22 | 4 | 18 | 17 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `SRE-P-5.xml` | 22 | 3 | 19 | 15 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `SRE-P-people-1.xml` | 69 | 7 | 62 | 29 | body_mass_inconsistent, crew_member_passive, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SRE-P-ysj-1.xml` | 26 | 3 | 23 | 20 | duplicate_part_child_type, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SRE-R0T.xml` | 71 | 4 | 67 | 11 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `SRE-R1-rcs.xml` | 21 | 7 | 14 | 8 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SRE-R2A.xml` | 29 | 4 | 25 | 26 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SRE-R2B.xml` | 35 | 5 | 30 | 21 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SRE-R2C.xml` | 74 | 6 | 68 | 37 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `SRE-R2D.xml` | 78 | 4 | 74 | 32 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `SRE-R3.xml` | 39 | 16 | 23 | 24 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SRE-R3B.xml` | 38 | 7 | 31 | 12 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `SRE-R3C.xml` | 47 | 10 | 37 | 11 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `SRE-R3D.xml` | 40 | 10 | 30 | 12 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `SRE-R3E.xml` | 33 | 8 | 25 | 12 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `SRE-drone-1.xml` | 15 | 3 | 12 | 17 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SimpleATV.xml` | 166 | 13 | 153 | 60 | body_mass_inconsistent, connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `SimpleBeast.xml` | 223 | 104 | 119 | 53 | body_mass_inconsistent, connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SimpleBot.xml` | 81 | 38 | 43 | 48 | crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `SimpleCargo.xml` | 50 | 13 | 37 | 19 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SimpleCopter.xml` | 100 | 24 | 76 | 27 | duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `SimpleCrew Spacecraft.xml` | 11 | 6 | 5 | 10 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `SimpleCrew.xml` | 203 | 119 | 84 | 29 | body_mass_inconsistent, connection_cycle_or_redundant_edge, crew_member_passive, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SimpleCub.xml` | 144 | 3 | 141 | 42 | body_mass_inconsistent, connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `SimpleDrone.xml` | 77 | 29 | 48 | 22 | duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SimpleFreighter.xml` | 134 | 50 | 84 | 15 | multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `SimpleHeavy.xml` | 106 | 35 | 71 | 22 | body_mass_inconsistent, connection_cycle_or_redundant_edge, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SimpleHypersonic.xml` | 74 | 25 | 49 | 28 | duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `SimpleMartian.xml` | 283 | 17 | 266 | 48 | connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `SimpleOffroad.xml` | 89 | 10 | 79 | 27 | body_mass_inconsistent, connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `SimpleRC.xml` | 196 | 49 | 147 | 25 | connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `SimpleRescue.xml` | 157 | 42 | 115 | 89 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `SimpleRetro.xml` | 105 | 45 | 60 | 37 | connection_cycle_or_redundant_edge, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `SimpleSub.xml` | 57 | 11 | 46 | 28 | body_mass_inconsistent, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `SimpleTrainer.xml` | 44 | 11 | 33 | 26 | body_mass_inconsistent, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `SimpleTransporter.xml` | 181 | 44 | 137 | 64 | connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `SimpleTruck.xml` | 128 | 3 | 125 | 36 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `SimpleVTOL.xml` | 75 | 27 | 48 | 37 | connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `SkyPalace2.xml` | 17 | 7 | 10 | 9 | engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `Test.xml` | 271 | 12 | 259 | 13 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `Trainer.xml` | 42 | 18 | 24 | 18 | connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `Wasp 3.0.xml` | 150 | 12 | 138 | 58 | body_mass_inconsistent, connection_cycle_or_redundant_edge, crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `Wasp2.0.xml` | 104 | 22 | 82 | 25 | crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `__designerTutorial1__.xml` | 16 | 9 | 7 | 11 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `__designerTutorialFirstFlight__.xml` | 16 | 2 | 14 | 18 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `__designerTutorialFirstOrbit__.xml` | 19 | 12 | 7 | 9 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `__designerTutorialFirstPayload__.xml` | 19 | 8 | 11 | 9 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `__designerTutorialFirstRace__.xml` | 16 | 3 | 13 | 14 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `__designerTutorialTheJump__.xml` | 7 | 2 | 5 | 14 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `__designerTutorialVerticalShot__.xml` | 8 | 3 | 5 | 7 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `__editor_2c26c19c-89f7-4ad5-b029-52b199bd362e__.xml` | 60 | 59 | 1 | 7 | crew_member_passive, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `__editor_32be9b7d-51d0-484d-abcf-73b7dbca96ce__.xml` | 35 | 14 | 21 | 27 | connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `__editor_6110f595-2b70-4799-8b08-468429460246__.xml` | 86 | 16 | 70 | 37 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `__editor__.xml` | 27 | 11 | 16 | 9 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `__editor_f8f33aab-bd2c-42d7-b0e4-50ea5111b1ed__.xml` | 5 | 5 | 0 | 5 | crew_member_passive, engine_performance_estimated, multi_body_merged, parachute_passive, staging_not_simulated |
| `__editor_fbee1cf9-622d-4207-bad0-6c7aba136721__.xml` | 15 | 5 | 10 | 17 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `__editor_level__.xml` | 6 | 3 | 3 | 6 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `__new__.xml` | 5 | 5 | 0 | 5 | crew_member_passive, engine_performance_estimated, multi_body_merged, parachute_passive, staging_not_simulated |
| `__new_career__.xml` | 1 | 1 | 0 | 1 | body_mass_inconsistent |
| `__new_plane__.xml` | 27 | 11 | 16 | 22 | crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `__optimumTrajectory__.xml` | 6 | 6 | 0 | 3 | engine_performance_estimated, part_rotation_not_simulated, staging_not_simulated |
| `__partIcons__.xml` | 3 | 3 | 0 | 2 | engine_performance_estimated, staging_not_simulated |
| `at-1.xml` | 8 | 3 | 5 | 7 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-2-pay.xml` | 15 | 8 | 7 | 9 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-2.xml` | 11 | 7 | 4 | 7 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-3-2-pay.xml` | 29 | 13 | 16 | 13 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-3-2.xml` | 19 | 12 | 7 | 9 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-3.xml` | 19 | 12 | 7 | 9 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-4-2.xml` | 19 | 11 | 8 | 10 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-4-fast.xml` | 18 | 11 | 7 | 9 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-4.xml` | 18 | 11 | 7 | 9 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-C-1-pro.xml` | 7 | 1 | 6 | 15 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `at-C-1.xml` | 6 | 1 | 5 | 14 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `at-C-2-fast-big.xml` | 15 | 5 | 10 | 17 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-C-2-fast-越野.xml` | 22 | 8 | 14 | 21 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-C-2-fast.xml` | 11 | 3 | 8 | 14 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `at-C-2.xml` | 11 | 3 | 8 | 14 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `at-C-3-fast.xml` | 15 | 5 | 10 | 17 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-H-1.xml` | 44 | 19 | 25 | 16 | body_mass_inconsistent, crew_member_passive, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-H-2.xml` | 36 | 16 | 20 | 14 | body_mass_inconsistent, crew_member_passive, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-P-1.xml` | 16 | 2 | 14 | 16 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `at-P-2A.xml` | 9 | 3 | 6 | 7 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-P-3-2.xml` | 16 | 3 | 13 | 13 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `at-P-3.xml` | 16 | 3 | 13 | 14 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `at-P-4.xml` | 17 | 2 | 15 | 16 | body_mass_inconsistent, duplicate_part_child_type, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-P-5-2.xml` | 26 | 10 | 16 | 20 | crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-P-5-S.xml` | 19 | 6 | 13 | 17 | duplicate_part_child_type, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-P-5.xml` | 28 | 12 | 16 | 21 | crew_member_passive, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-R-fast.xml` | 6 | 3 | 3 | 6 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-R1-B-pay.xml` | 19 | 4 | 15 | 14 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-R1-B-pay1+2.xml` | 44 | 5 | 39 | 30 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-R1-B-pay2.xml` | 29 | 4 | 25 | 26 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-R1-B-pay3.xml` | 35 | 5 | 30 | 21 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-R1-B-pay5.xml` | 75 | 7 | 68 | 37 | body_mass_inconsistent, connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-R1-B-slot.xml` | 6 | 4 | 2 | 7 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-R1-B.xml` | 5 | 3 | 2 | 5 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-R1.xml` | 5 | 3 | 2 | 5 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-R2.xml` | 8 | 3 | 5 | 6 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-R3.xml` | 11 | 4 | 7 | 7 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-R5-Leg.xml` | 8 | 3 | 5 | 6 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-R7.xml` | 32 | 4 | 28 | 12 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-S-1-2.xml` | 12 | 3 | 9 | 7 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-S-1.xml` | 12 | 3 | 9 | 7 | body_mass_inconsistent, engine_performance_estimated, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-SRE-R1-cly.xml` | 15 | 8 | 7 | 11 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-SRE-R3B.xml` | 37 | 7 | 30 | 11 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-Space-1.xml` | 59 | 26 | 33 | 24 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `at-drone-1.xml` | 26 | 10 | 16 | 11 | body_mass_inconsistent, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `at-m.xml` | 11 | 9 | 2 | 2 | part_rotation_not_simulated, unsupported_part_type |
| `at.xml` | 1 | 1 | 0 | 1 | crew_member_passive |
| `boat-1.xml` | 28 | 11 | 17 | 18 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `drone-1.xml` | 18 | 1 | 17 | 7 | body_mass_inconsistent, multi_body_merged, part_rotation_not_simulated, unsupported_part_type |
| `drone-2-fly.xml` | 13 | 1 | 12 | 12 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `drone-3-2.xml` | 15 | 5 | 10 | 11 | body_mass_inconsistent, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `drone-4.xml` | 19 | 3 | 16 | 21 | body_mass_inconsistent, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, staging_not_simulated, unsupported_part_type |
| `exp.xml` | 35 | 14 | 21 | 27 | connection_cycle_or_redundant_edge, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, parachute_passive, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
| `helicopter-1.xml` | 31 | 6 | 25 | 22 | crew_member_passive, duplicate_part_child_type, multi_body_merged, part_rotation_not_simulated, propellant_in_unsupported_part_dropped, unsupported_part_type |
| `ktfj00001.xml` | 99 | 38 | 61 | 21 | body_mass_inconsistent, crew_member_passive, duplicate_part_child_type, engine_performance_estimated, multi_body_merged, part_rotation_not_simulated, staging_not_simulated, unsupported_part_type |
