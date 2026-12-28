//! Verification report rendering (Markdown + JSON).

use crate::benches::{BenchResult, VerificationReport};
use std::fs;
use std::path::{Path, PathBuf};

fn fmt_value(v: f64) -> String {
    if v.is_nan() {
        "NaN".to_string()
    } else if v != 0.0 && (v.abs() < 1.0e-3 || v.abs() >= 1.0e6) {
        format!("{v:.6e}")
    } else {
        format!("{v:.6}")
    }
}

fn verdict(r: &BenchResult) -> &'static str {
    if r.passed {
        "PASS（AI 自测通过）"
    } else {
        "FAIL（AI 自测未通过）"
    }
}

pub fn render_markdown(report: &VerificationReport) -> String {
    let mut s = String::new();
    s.push_str("# PCWEngine 精度验收自主测试报告\n\n");
    s.push_str(&format!("- 报告版本：`{}`\n", report.report_version));
    s.push_str(&format!("- 核心版本：`pcw-core {}`\n", report.engine_version));
    s.push_str(&format!("- 平台：`{}`\n", report.platform));
    s.push_str(&format!("- 生成时间：{}（unix {}）\n", report.generated_utc, report.generated_unix_s));
    s.push_str(&format!(
        "- 汇总：**{}/{} 项通过**，AI 自测{}；阈值均为**草案**，最终通过标准**待人工签核**\n\n",
        report.passed_count,
        report.total_count,
        if report.passed_all { "全部通过" } else { "存在未通过项" }
    ));
    s.push_str("> 说明：本报告由 AI 执行系统按 `10_Verification.md` 自动运行生成。所有阈值来自草案数值，未经过人工签核（见 10 / 12 文档）。\n\n");

    s.push_str("## 汇总表\n\n");
    s.push_str("| # | 基准 | 指标 | 实测值 | 单位 | 判定条件（草案阈值） | 结果 |\n");
    s.push_str("|---|------|------|--------|------|----------------------|------|\n");
    for r in &report.results {
        s.push_str(&format!(
            "| {} {} | {} | `{}` | {} | {} | {} {} | {} |\n",
            r.code,
            r.id,
            r.name,
            r.metric,
            fmt_value(r.value),
            r.unit,
            r.comparator,
            fmt_value(r.threshold),
            verdict(r)
        ));
    }
    s.push('\n');

    s.push_str("## 逐项明细\n\n");
    for r in &report.results {
        s.push_str(&format!("### {} {}（{}）\n\n", r.code, r.name, r.id));
        s.push_str(&format!("- 指标：`{}` = {} {}\n", r.metric, fmt_value(r.value), r.unit));
        s.push_str(&format!(
            "- 判定：{} {} {} → **{}**\n",
            fmt_value(r.value),
            r.comparator,
            fmt_value(r.threshold),
            verdict(r)
        ));
        s.push_str(&format!("- 阈值状态：{}\n", r.threshold_status));
        s.push_str(&format!("- 耗时：{:.1} ms\n", r.duration_ms));
        s.push_str("- 细节：\n\n```json\n");
        match serde_json::to_string_pretty(&r.details) {
            Ok(pretty) => s.push_str(&pretty),
            Err(e) => s.push_str(&format!("{{\"error\": \"{e}\"}}")),
        }
        s.push_str("\n```\n\n");
    }

    s.push_str("## 备注\n\n");
    for n in &report.notes {
        s.push_str(&format!("- {n}\n"));
    }
    s.push_str("\n## 人工签核\n\n");
    s.push_str("- [ ] 确认 1–8 项阈值与通过标准（当前为草案）\n");
    s.push_str("- [ ] 确认渲染/表现层验收（不在本报告范围，见 07）\n");
    s.push_str("- 签核人：__________    日期：__________\n");
    s
}

pub fn write_report(report: &VerificationReport, out_dir: &Path) -> Result<(PathBuf, PathBuf), String> {
    fs::create_dir_all(out_dir).map_err(|e| format!("create '{}': {e}", out_dir.display()))?;
    let json_path = out_dir.join("verification_report.json");
    let md_path = out_dir.join("verification_report.md");
    let json_text = serde_json::to_string_pretty(report).map_err(|e| e.to_string())?;
    fs::write(&json_path, json_text).map_err(|e| format!("write json report: {e}"))?;
    fs::write(&md_path, render_markdown(report)).map_err(|e| format!("write md report: {e}"))?;
    Ok((md_path, json_path))
}