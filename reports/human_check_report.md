# PCWEngine 人工介入预检报告（human_check.py）

- 生成时间：2026-12-28 06:02:59 UTC
- 平台：Windows-11-10.0.26300-SP0；Python 3.13.16
- 仓库提交：494b6a5 (dirty: 18)
- 预检结论：**READY — 可进入人工测试/签核**
- 检查项汇总：PASS 14 / FAIL 0 / SKIP 0

## 自动化检查清单

| 编号 | 检查项 | 状态 | 耗时(ms) | 说明 |
|------|--------|------|----------|------|
| H01 | 运行环境 Python | PASS | 0.0 | Python 3.13.16 (Windows AMD64) |
| H02 | Git 仓库状态 | PASS | 94.5 | HEAD=494b6a5 工作区有未提交改动: 18 项 |
| H03 | release 构建产物（pcw-headless + pcw_protocol 库） | PASS | 0.2 | target\release\pcw-headless.exe（2851 KiB）；pcw_protocol.dll |
| H04 | Rust 测试 cargo test --workspace | PASS | 5208.3 | 全部测试通过：41 项（workspace 单元测试 + 协议/渲染/场景集成测试），失败 0 |
| H05 | 验收基准 verify（B1–B8） | PASS | 1218.1 | 退出码 0，8/8 项通过（AI 自测）；报告已刷新 reports\verification_report.json |
| H06 | 阈值草案标注与报告完整性 | PASS | 0.2 | JSON draft_thresholds=true；8 项 threshold_status 均为草案；Markdown 含人工签核区 |
| H07 | 场景导出 scenarios/*.json | PASS | 56.5 | 10 个场景 JSON 已导出并校验（dt_core 与 name 一致） |
| H08 | 无头运行 run（含 scenario.commands 脚本输入） | PASS | 32.3 | run 700 tick（35.0 s）完成；scenario.commands 脚本已应用，事件 2 条，state_hash=30b9138d85feb920，耗时 3.99 ms |
| H09 | 录制 record / 回放 replay 一致性 | PASS | 81.3 | 录制 commands=2、checkpoints=21；回放 700 tick、比对 21 检查点、mismatch=0 |
| H10 | 协议演示 serve --script examples/serve_demo.jsonl | PASS | 33.4 | 13 个请求响应符合预期（10 成功 / 权限拒绝 / 未知操作 / 协议不兼容），另有 3 条事件通知 |
| H11 | 协议客户端交互 + 人工授权 + 审计（pcwtools.EngineClient） | PASS | 20.1 | 握手/权限默认拒绝/AI 自授权被拒/human 授权/改状态/审计全部符合预期；100 tick 后高度 126.8 m |
| H12 | C ABI 实际加载调用（ctypes） | PASS | 2.1 | pcw_protocol.dll: pcw/1 v1；hello/step/通知/默认拒绝/人工授权/错误处理 全部正常 |
| H13 | 交互式 REPL 冒烟（python -m pcwtools repl） | PASS | 243.5 | REPL 管道冒烟通过：hello / throttle / step / derived / 默认拒绝 / grant / set_state / audit / quit |
| H14 | serve --tcp 真实 TCP 套接字协议往返 | PASS | 538.5 | 127.0.0.1:49686 TCP：hello → send_input → step 50 → derived（高度 33.5 m）；事件通知 1 条（EngineIgnition） |

## 自主验收指标快照（AI 自测；阈值均为草案，待人工签核）

| 项 | 基准 | 指标 | 实测 | 单位 | 草案判定 | AI 自测 |
|----|------|------|------|------|----------|---------|
| B1 | 轨道传播 24h | `position_error / orbital_radius` | 7.4544e-08 | ratio | < 0.01 | PASS |
| B2 | 再入弹道落点偏差 | `landing_range_deviation / reference_range` | 2.2714e-05 | ratio | < 0.05 | PASS |
| B3 | 能量/质量守恒 | `max(energy_rel_err, mass_rel_err, rocket_eq_dv_rel_err)` | 1.1127e-04 | ratio | < 0.001 | PASS |
| B4 | 参考系切换连续性 | `max_frame_continuity_error` | 0.000000 | m | <= 1e-05 | PASS |
| B5 | 相对论速度上限 v < c | `max_observed_speed / c` | 1.000000 | ratio | < 1.0 | PASS |
| B6 | 固定步长（加速下步长序列不变、不丢步） | `step_sequence_mismatch_count` | 0.000000 | count | == 0.0 | PASS |
| B7 | 回放确定性（哈希一致） | `replay_mismatch_count` | 0.000000 | count | == 0.0 | PASS |
| B8 | 4GB 内存预算 | `peak_working_set` | 202.914062 | MiB | <= 4096.0 | PASS |

- 报告文件：`reports/verification_report.md`、`reports/verification_report.json`（生成于 2026-12-28 06:02:58 UTC）
- 通过项：8/8；`draft_thresholds=True`

## 下一步（人工介入）

1. 阅读 `HUMAN_TEST_GUIDE.md`（人工测试介入指南）并逐项体验交互式 REPL。
2. 阅读 `reports/verification_report.md`，逐项核对 B1–B8 的阈值与度量口径；有修订意见时写入 `12_OpenItems.md` 决策记录。
3. 如需记录签核：复制 `reports/human_signoff_template.md` 为 `reports/human_signoff.md`，填写后提交。
4. 渲染/表现层（07）、多人网络传输（08）、FFRE/人数上限等开放项仍需人工决策（见 `12_OpenItems.md`）。

