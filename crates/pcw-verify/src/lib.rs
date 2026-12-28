//! PCWVerify: executable verification benchmarks (10_Verification) and report generation.

pub mod benches;
pub mod report;
pub mod scenarios;

pub use benches::{run_all, run_all_benchmarks, BenchResult, VerificationReport};
pub use report::{render_markdown, write_report};