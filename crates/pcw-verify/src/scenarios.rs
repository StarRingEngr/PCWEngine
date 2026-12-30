//! Verification / sample scenarios built programmatically from the core scenario model.

use pcw_core::builder::PartPlacement;
use pcw_core::command::{Command, Permission};
use pcw_core::domain::propulsion::{EngineKind, EngineSpec};
use pcw_core::math::{Quat, Vec3};
use pcw_core::scenario::{EntityDef, FrameDef, ResourceDef, Scenario, ScheduledCommand};
use serde_json::json;
use std::collections::BTreeMap;

pub const MU_EARTH: f64 = 3.986004418e14;
pub const R_EARTH: f64 = 6.371e6;
pub const SOI_EARTH: f64 = 9.24e8;
pub const ROT_EARTH: f64 = 7.2921159e-5;
pub const AU: f64 = 1.495978707e11;
pub const MU_SUN: f64 = 1.32712440018e20;
pub const MU_MOON: f64 = 4.9028e12;
pub const R_MOON: f64 = 1.737e6;
pub const SOI_MOON: f64 = 6.6e7;
pub const D_MOON: f64 = 3.844e8;
pub const V_MOON: f64 = 1022.0;

pub fn earth_frame() -> FrameDef {
    FrameDef {
        name: "Earth".to_string(),
        kind: "planet".to_string(),
        parent: None,
        mu: MU_EARTH,
        radius: R_EARTH,
        soi_radius: SOI_EARTH,
        pos: Vec3::ZERO,
        vel: Vec3::ZERO,
        rotation_rate: ROT_EARTH,
    }
}

pub fn point_entity(name: &str, frame: &str, pos: Vec3, vel: Vec3, mass: f64) -> EntityDef {
    EntityDef {
        name: name.to_string(),
        kind: "vessel".to_string(),
        frame: frame.to_string(),
        pos,
        vel,
        attitude: Quat::IDENTITY,
        ang_vel: Vec3::ZERO,
        mass: Some(mass),
        dry_mass: Some(mass),
        inertia_diag: None,
        resources: BTreeMap::new(),
        parts: None,
        primary_uid: None,
        engine: None,
        throttle: 0.0,
        tags: BTreeMap::new(),
        landed: false,
        stage_plan: None,
    }
}

/// B1: 24 h LEO propagation with two-body gravity (reference: analytic Kepler).
pub fn orbit_24h_scenario() -> Scenario {
    let r0 = R_EARTH + 400_000.0;
    let v_circ = (MU_EARTH / r0).sqrt();
    let mut domains = BTreeMap::new();
    domains.insert(
        "orbit".to_string(),
        json!({"integrator": "rk4", "include_perturbations": false, "step_ticks": 1}),
    );
    Scenario {
        name: "b1_orbit_24h_leo".to_string(),
        description: "24 h circular LEO propagation (400 km altitude), RK4 fixed step 10 s".to_string(),
        dt_core: 10.0,
        root_name: "SSB".to_string(),
        frames: vec![earth_frame()],
        domains,
        entities: vec![point_entity(
            "Satellite",
            "Earth",
            Vec3::new(r0, 0.0, 0.0),
            Vec3::new(0.0, v_circ, 0.0),
            500.0,
        )],
        ..Default::default()
    }
}

/// B2: ballistic reentry, spherical non-rotating Earth, exponential atmosphere, BC = 300 kg/m^2.
pub fn reentry_scenario() -> Scenario {
    let r0 = R_EARTH + 120_000.0;
    let speed = 7800.0;
    let gamma = -2.0_f64.to_radians();
    let vel = Vec3::new(speed * gamma.sin(), speed * gamma.cos(), 0.0);
    let mut domains = BTreeMap::new();
    domains.insert(
        "orbit".to_string(),
        json!({"integrator": "rk4", "include_perturbations": false, "step_ticks": 1}),
    );
    domains.insert(
        "atmosphere".to_string(),
        json!({
            "body": "Earth",
            "rho0": 1.225,
            "scale_height": 7200.0,
            "top_altitude": 200000.0,
            "cd": 1.0,
            "cl": 0.0,
            "area": 1.0,
            "heat_coeff": 1.7415e-4,
            "nose_radius": 0.1,
            "step_ticks": 1
        }),
    );
    domains.insert(
        "ground".to_string(),
        json!({"body": "Earth", "surface_radius": R_EARTH, "restitution": 0.0, "friction_mu": 0.0, "landed_speed_threshold": 5.0, "step_ticks": 1}),
    );
    let mut earth = earth_frame();
    earth.rotation_rate = 0.0;
    let mut ent = point_entity("Ballistic RV", "Earth", Vec3::new(r0, 0.0, 0.0), vel, 300.0);
    ent.tags.insert("cd".to_string(), "1.0".to_string());
    ent.tags.insert("area".to_string(), "1.0".to_string());
    ent.tags.insert("cl".to_string(), "0.0".to_string());
    ent.tags.insert("nose_radius".to_string(), "0.1".to_string());
    ent.tags.insert("contact_radius".to_string(), "0.0".to_string());
    Scenario {
        name: "b2_reentry_ballistic".to_string(),
        description: "Ballistic reentry from 120 km at 7.8 km/s, flight path -2 deg, beta=300 kg/m^2"
            .to_string(),
        dt_core: 0.02,
        root_name: "SSB".to_string(),
        frames: vec![earth],
        domains,
        entities: vec![ent],
        ..Default::default()
    }
}

/// Same as reentry but with thermal protection model enabled (sample scenario).
pub fn reentry_thermal_scenario() -> Scenario {
    let mut s = reentry_scenario();
    s.name = "reentry_ballistic_thermal".to_string();
    s.domains.insert(
        "thermal".to_string(),
        json!({"initial_temp": 293.15, "ambient_temp": 3.0, "emissivity": 0.8, "absorptivity": 1.0,
               "area": 1.0, "heat_capacity_per_kg": 900.0, "skin_mass_fraction": 0.1,
               "conduction_per_kg": 5.0, "overheat_temp": 1200.0, "max_internal_dt": 0.5, "step_ticks": 1}),
    );
    s
}

/// B3a: elliptic orbit (e = 0.2) for energy conservation.
pub fn orbit_elliptic_scenario() -> Scenario {
    let rp = 7.0e6;
    let e = 0.2;
    let a = rp / (1.0 - e);
    let vp = (MU_EARTH * (2.0 / rp - 1.0 / a)).sqrt();
    let mut domains = BTreeMap::new();
    domains.insert(
        "orbit".to_string(),
        json!({"integrator": "rk4", "include_perturbations": false, "step_ticks": 1}),
    );
    Scenario {
        name: "orbit_elliptic_e02".to_string(),
        description: "Elliptic two-body orbit (e=0.2, rp=7000 km), RK4 10 s".to_string(),
        dt_core: 10.0,
        root_name: "SSB".to_string(),
        frames: vec![earth_frame()],
        domains,
        entities: vec![point_entity(
            "EllipticSat",
            "Earth",
            Vec3::new(rp, 0.0, 0.0),
            Vec3::new(0.0, vp, 0.0),
            500.0,
        )],
        ..Default::default()
    }
}

/// Chemical rocket engine used by benchmarks and samples.
pub fn chem_engine(thrust: f64, isp: f64) -> EngineSpec {
    EngineSpec {
        kind: EngineKind::Chemical,
        name: "BenchChem".to_string(),
        thrust_vac: thrust,
        isp_vac: isp,
        propellant: "propellant".to_string(),
        power_draw_w: 0.0,
        power_resource: "power".to_string(),
        thrust_dir_body: Vec3::X,
        metadata: BTreeMap::new(),
        ..EngineSpec::default()
    }
}

/// B3b: rocket burn in zero gravity (mass conservation + rocket equation).
pub fn rocket_burn_scenario() -> Scenario {
    let mut domains = BTreeMap::new();
    domains.insert("propulsion".to_string(), json!({"step_ticks": 1}));
    let mut ent = point_entity("Rocket", "Earth", Vec3::ZERO, Vec3::ZERO, 1000.0);
    ent.dry_mass = Some(500.0);
    ent.mass = Some(1000.0);
    ent.engine = Some(chem_engine(60_000.0, 345.0));
    ent.throttle = 1.0;
    ent.resources.insert(
        "propellant".to_string(),
        ResourceDef {
            amount: 500.0,
            capacity: 500.0,
            density: 1.0,
        },
    );
    ent.tags.insert("no_gravity".to_string(), "true".to_string());
    Scenario {
        name: "rocket_burn_zero_g".to_string(),
        description: "60 kN / 345 s chemical burn for 20 s in zero gravity (no orbit domain)"
            .to_string(),
        dt_core: 0.01,
        root_name: "FreeSpace".to_string(),
        frames: vec![earth_frame()],
        domains,
        entities: vec![ent],
        ..Default::default()
    }
}

/// B4: Earth–Moon SOI crossing scenario.
pub fn earth_moon_switch_scenario() -> Scenario {
    let mut frames = Vec::new();
    frames.push(FrameDef {
        name: "Earth".to_string(),
        kind: "planet".to_string(),
        parent: None,
        mu: MU_EARTH,
        radius: R_EARTH,
        soi_radius: SOI_EARTH,
        pos: Vec3::ZERO,
        vel: Vec3::ZERO,
        rotation_rate: ROT_EARTH,
    });
    frames.push(FrameDef {
        name: "Moon".to_string(),
        kind: "moon".to_string(),
        parent: Some("Earth".to_string()),
        mu: MU_MOON,
        radius: R_MOON,
        soi_radius: SOI_MOON,
        pos: Vec3::new(D_MOON, 0.0, 0.0),
        vel: Vec3::new(0.0, V_MOON, 0.0),
        rotation_rate: 2.66e-6,
    });
    let mut domains = BTreeMap::new();
    domains.insert(
        "orbit".to_string(),
        json!({"integrator": "rk4", "include_perturbations": true, "step_ticks": 1}),
    );
    // Start just outside Moon SOI (6.7e7 m > 6.6e7 m from Moon centre), moving towards the Moon.
    let start_dist = 6.7e7;
    let pos = Vec3::new(D_MOON - start_dist, 0.0, 0.0);
    let vel = Vec3::new(1100.0, V_MOON, 0.0);
    Scenario {
        name: "b4_earth_moon_soi_switch".to_string(),
        description: "Entity crossing the Moon SOI sphere from Earth frame; N-body gravity".to_string(),
        dt_core: 50.0,
        root_name: "EarthMoonBarycenter".to_string(),
        frames,
        domains,
        entities: vec![point_entity("Probe", "Earth", pos, vel, 500.0)],
        ..Default::default()
    }
}

/// B5: speed limit v < c scenario with a thrusting low-mass probe and huge Isp.
pub fn speed_limit_scenario() -> Scenario {
    let mut domains = BTreeMap::new();
    domains.insert("propulsion".to_string(), json!({"step_ticks": 1}));
    let mut probe = point_entity("LightProbe", "Earth", Vec3::new(R_EARTH + 1.0e7, 0.0, 0.0), Vec3::ZERO, 1.0);
    probe.dry_mass = Some(1.0);
    probe.engine = Some(chem_engine(1.0, 1.0e12));
    probe.engine.as_mut().unwrap().thrust_vac = 1.0e6;
    probe.throttle = 1.0;
    probe.resources.insert(
        "propellant".to_string(),
        ResourceDef {
            amount: 1.0e6,
            capacity: 1.0e6,
            density: 0.0,
        },
    );
    Scenario {
        name: "b5_relativistic_speed_limit".to_string(),
        description: "Constant thrust pushes a 1 kg probe to the speed limit; v < c must hold"
            .to_string(),
        dt_core: 1.0,
        root_name: "FreeSpace".to_string(),
        frames: vec![earth_frame()],
        domains,
        entities: vec![probe],
        granted: vec![Permission::StateModify],
        ..Default::default()
    }
}

/// Rocket assembly on the launch pad (M2/M3 sample + B6/B7/B8 base).
pub fn rocket_assembly_placements() -> Vec<PartPlacement> {
    vec![
        PartPlacement::new("capsule_mk1", Vec3::new(0.0, 0.0, 0.0), 1.0, None),
        PartPlacement::new("decoupler", Vec3::new(0.0, 0.0, 1.65), 1.0, Some(0)),
        PartPlacement::new("fuel_tank_small", Vec3::new(0.0, 0.0, 2.6), 1.0, Some(1)),
        PartPlacement::new("engine_chem_m", Vec3::new(0.0, 0.0, 3.8), 1.0, Some(2)),
    ]
}

/// Full launch-pad rocket assembly sample (orbit + propulsion + ground + thermal + structure).
pub fn rocket_assembly_scenario() -> Scenario {
    let mut domains = BTreeMap::new();
    domains.insert(
        "propulsion".to_string(),
        json!({"step_ticks": 1}),
    );
    domains.insert(
        "orbit".to_string(),
        json!({"integrator": "rk4", "include_perturbations": false, "step_ticks": 1}),
    );
    domains.insert(
        "ground".to_string(),
        json!({"body": "Earth", "restitution": 0.0, "friction_mu": 0.3, "landed_speed_threshold": 5.0, "step_ticks": 1}),
    );
    domains.insert(
        "thermal".to_string(),
        json!({"step_ticks": 10, "max_internal_dt": 0.5}),
    );
    domains.insert("structure".to_string(), json!({"step_ticks": 1}));

    let mut ent = EntityDef {
        name: "LaunchVehicle".to_string(),
        kind: "vessel".to_string(),
        frame: "Earth".to_string(),
        pos: Vec3::new(R_EARTH + 2.0, 0.0, 0.0),
        vel: Vec3::ZERO,
        attitude: Quat::from_axis_angle(Vec3::Y, -std::f64::consts::FRAC_PI_2),
        ang_vel: Vec3::ZERO,
        mass: None,
        dry_mass: None,
        inertia_diag: None,
        resources: BTreeMap::new(),
        parts: Some(rocket_assembly_placements()),
        primary_uid: None,
        engine: None,
        throttle: 0.0,
        tags: BTreeMap::new(),
        landed: false,
        stage_plan: None,
    };
    ent.tags.insert("contact_radius".to_string(), "2.0".to_string());
    Scenario {
        name: "rocket_assembly_launch".to_string(),
        description: "4-part rocket assembly on Earth pad; throttle up 30 s, then coast".to_string(),
        dt_core: 0.05,
        root_name: "SSB".to_string(),
        frames: vec![earth_frame()],
        domains,
        entities: vec![ent],
        commands: vec![
            ScheduledCommand {
                tick: 0,
                source: "ai:pilot".to_string(),
                command: Command::SendInput {
                    entity: 1,
                    throttle: Some(1.0),
                    pitch: None,
                    yaw: None,
                    roll: None,
                },
            },
            ScheduledCommand {
                tick: 600,
                source: "ai:pilot".to_string(),
                command: Command::SendInput {
                    entity: 1,
                    throttle: Some(0.0),
                    pitch: None,
                    yaw: None,
                    roll: None,
                },
            },
        ],
        ..Default::default()
    }
}

/// B6/B7 base: rocket with engine + orbit + thermal (multi-interval domains, throttle pulse).
pub fn fixed_step_scenario() -> Scenario {
    let mut domains = BTreeMap::new();
    domains.insert("propulsion".to_string(), json!({"step_ticks": 1}));
    domains.insert(
        "orbit".to_string(),
        json!({"integrator": "rk4", "include_perturbations": false, "step_ticks": 1}),
    );
    domains.insert("thermal".to_string(), json!({"step_ticks": 3, "max_internal_dt": 0.5}));
    let mut ent = point_entity(
        "Burner",
        "Earth",
        Vec3::new(R_EARTH + 300_000.0, 0.0, 0.0),
        Vec3::new(0.0, 7900.0, 0.0),
        2500.0,
    );
    ent.dry_mass = Some(500.0);
    ent.engine = Some(chem_engine(60_000.0, 345.0));
    ent.throttle = 1.0;
    ent.resources.insert(
        "propellant".to_string(),
        ResourceDef {
            amount: 2000.0,
            capacity: 2000.0,
            density: 1.0,
        },
    );
    Scenario {
        name: "fixed_step_multi_domain".to_string(),
        description: "Orbit + propulsion (every tick) + thermal (every 3 ticks), thrusting rocket"
            .to_string(),
        dt_core: 1.0,
        root_name: "SSB".to_string(),
        frames: vec![earth_frame()],
        domains,
        entities: vec![ent],
        ..Default::default()
    }
}

/// B8: 1000 assembled vessels in LEO (3000 parts) for the 4 GB memory budget benchmark.
pub fn memory_budget_scenario(n_entities: usize) -> Scenario {
    let mut domains = BTreeMap::new();
    domains.insert("propulsion".to_string(), json!({"step_ticks": 1}));
    domains.insert(
        "orbit".to_string(),
        json!({"integrator": "rk4", "include_perturbations": false, "step_ticks": 1}),
    );
    domains.insert("thermal".to_string(), json!({"step_ticks": 10}));
    let r0 = R_EARTH + 400_000.0;
    let v0 = (MU_EARTH / r0).sqrt();
    let placements = vec![
        PartPlacement::new("probe_core", Vec3::new(0.0, 0.0, 0.0), 1.0, None),
        PartPlacement::new("fuel_tank_small", Vec3::new(0.0, 0.0, 1.3), 0.5, Some(0)),
        PartPlacement::new("engine_electric", Vec3::new(0.0, 0.0, 2.4), 1.0, Some(1)),
    ];
    let mut entities = Vec::with_capacity(n_entities);
    for i in 0..n_entities {
        let phase = i as f64 * 0.0005;
        let (s, c) = phase.sin_cos();
        let mut e = EntityDef {
            name: format!("Vessel-{i:04}"),
            kind: "vessel".to_string(),
            frame: "Earth".to_string(),
            pos: Vec3::new(r0 * c, r0 * s, 0.0),
            vel: Vec3::new(-v0 * s, v0 * c, 0.0),
            attitude: Quat::IDENTITY,
            ang_vel: Vec3::ZERO,
            mass: None,
            dry_mass: None,
            inertia_diag: None,
            resources: {
                let mut m = BTreeMap::new();
                m.insert(
                    "power".to_string(),
                    ResourceDef {
                        amount: 3.0e7,
                        capacity: 3.6e7,
                        density: 0.0,
                    },
                );
                m
            },
            parts: Some(placements.clone()),
            primary_uid: None,
            engine: None,
            throttle: 0.0,
            tags: BTreeMap::new(),
            landed: false,
            stage_plan: None,
        };
        e.tags.insert("area".to_string(), "0.5".to_string());
        entities.push(e);
    }
    Scenario {
        name: "b8_memory_1000_vessels".to_string(),
        description: "1000 assembled 3-part vessels in LEO with recording and sparse history"
            .to_string(),
        dt_core: 2.0,
        root_name: "SSB".to_string(),
        frames: vec![earth_frame()],
        domains,
        entities,
        history: pcw_core::state::HistoryConfig {
            enabled: true,
            interval_ticks: 20,
            max_frames: 24,
        },
        ..Default::default()
    }
}

/// Sample scenario: floating boat / ocean waves.
pub fn ocean_float_scenario() -> Scenario {
    let mut domains = BTreeMap::new();
    domains.insert(
        "orbit".to_string(),
        json!({"integrator": "rk4", "include_perturbations": false, "step_ticks": 1}),
    );
    domains.insert(
        "ocean".to_string(),
        json!({"body": "Earth", "water_level": 0.0, "water_density": 1025.0, "vessel_height": 2.0,
               "area_horizontal": 4.0, "cd_horizontal": 0.8, "wave_amplitude": 0.5,
               "wave_length": 50.0, "wave_period": 6.0, "step_ticks": 1}),
    );
    let mut ent = point_entity(
        "FloatingBoat",
        "Earth",
        Vec3::new(R_EARTH + 2.0, 0.0, 0.0),
        Vec3::new(0.0, 5.0, 0.0),
        1000.0,
    );
    ent.kind = "boat".to_string();
    ent.tags.insert("vessel_height".to_string(), "2.0".to_string());
    ent.tags.insert("area_horizontal".to_string(), "4.0".to_string());
    ent.tags.insert("cd_horizontal".to_string(), "0.8".to_string());
    Scenario {
        name: "ocean_float".to_string(),
        description: "1000 kg boat dropping onto wavy water surface".to_string(),
        dt_core: 0.01,
        root_name: "SSB".to_string(),
        frames: vec![earth_frame()],
        domains,
        entities: vec![ent],
        ..Default::default()
    }
}

/// Sample scenario: simplified rover driving on spherical ground.
pub fn ground_rover_scenario() -> Scenario {
    let mut domains = BTreeMap::new();
    domains.insert(
        "orbit".to_string(),
        json!({"integrator": "rk4", "include_perturbations": false, "step_ticks": 1}),
    );
    domains.insert(
        "ground".to_string(),
        json!({"body": "Earth", "restitution": 0.0, "friction_mu": 0.5, "landed_speed_threshold": 5.0, "step_ticks": 1}),
    );
    let mut ent = point_entity(
        "Rover",
        "Earth",
        Vec3::new(R_EARTH, 0.0, 0.0),
        Vec3::ZERO,
        500.0,
    );
    ent.kind = "rover".to_string();
    ent.landed = true;
    // Body +X is the rover's forward axis; point it along the local tangent (+Z) so
    // traction is not parallel to the radial surface normal at the initial +X surface point.
    ent.attitude = Quat::from_axis_angle(Vec3::Y, -std::f64::consts::FRAC_PI_2);
    ent.throttle = 0.5;
    ent.tags.insert("drive_accel".to_string(), "3.0".to_string());
    Scenario {
        name: "ground_rover".to_string(),
        description: "Rover at 50% throttle driving on spherical Earth surface".to_string(),
        dt_core: 0.05,
        root_name: "SSB".to_string(),
        frames: vec![earth_frame()],
        domains,
        entities: vec![ent],
        ..Default::default()
    }
}

/// List of runnable sample scenarios exported into the repository `scenarios/` directory.
pub fn sample_scenarios() -> Vec<Scenario> {
    vec![
        orbit_24h_scenario(),
        reentry_scenario(),
        reentry_thermal_scenario(),
        orbit_elliptic_scenario(),
        rocket_burn_scenario(),
        earth_moon_switch_scenario(),
        rocket_assembly_scenario(),
        ocean_float_scenario(),
        ground_rover_scenario(),
        fixed_step_scenario(),
    ]
}