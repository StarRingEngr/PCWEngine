# PCWEngine 人工验收签核单（模板）

> 本文件由 `scripts/human_check.py` 生成。请复制为 `reports/human_signoff.md` 后填写并提交；不要直接修改模板。

- 预检生成时间：2026-12-28 06:02:59 UTC
- 仓库提交：494b6a5 (dirty: 18)
- 自动化预检结果：PASS 14 / FAIL 0 / SKIP 0（详见 `reports/human_check_report.md`）
- 验收基准：8/8 AI 自测通过（阈值全部为草案）

## 人工检查项

- [ ] 已复跑 `python scripts\human_check.py`（非 `--fast`）并查看输出与 `reports/human_check_report.md`
- [ ] 已阅读 `reports/verification_report.md`，确认 B1–B8 的阈值数值与度量口径
  - [ ] B1（<1% 轨道半径）是否改为更严格阈值（例如 km 级）
  - [ ] B2（<5% 落点偏差）是否保持；是否接受参考解复用核心 DOPRI5 的残余风险（建议用独立工具复核一次）
  - [ ] B4 新增连续性阈值 ≤1e-5 m / ≤1e-9 m/s 是否认可
  - [ ] B8 峰值工作集度量口径（整验证进程、GetProcessMemoryInfo）是否认可
- [ ] 已按 `HUMAN_TEST_GUIDE.md` 完成 REPL 人工体验：默认拒绝 → human 授权 → set_state → audit；record → replay
- [ ] 已确认渲染层边界：`pcw-render-host` 仅为只读占位（07 由人工主攻）
- [ ] 已审阅 `12_OpenItems.md` 的开放项与决策记录，明确后续处置

## 签核结论

- [ ] 通过——阈值按 10 文档草案生效
- [ ] 通过——但阈值/口径有修订（修订内容已写入 `12_OpenItems.md` 决策记录）
- [ ] 暂缓 / 不通过（原因：______________________________）

签核人：________________    日期：________________    备注：________________________________

