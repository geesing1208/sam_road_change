> 第二轮正在继续：以下是上一轮 v9 的撤回及复测记录，不代表当前修改效果。最新工作见 REVIEW_REDUCTION_ROUND2.md。

# 道路变化检测优化：未达标及撤回记录

**目前没有达到“大幅降量并保留多数真实变化”的目标，没有最终插件包。此前 84→58、577→488 的筛选实验已撤回，不能作为当前代码的效果。**

原实验用“缺少支持证据”暂缓复核，控制数量不足时可能掩盖配准风险；暂缓对象虽写入审计文件，却没有默认界面的恢复入口。完整保留审计几何不等于保留可用的复核入口，因此删除该模块及两处生产调用，原实验和报告保存到 `_work/review_reduction_20261102/withdrawn_selector/`。

## 当前可比复测

| 项目/日期对 | 旧 Auto 送审 | 当前送审 | 人工 keep | 同类部分或完整相交 | 完整覆盖 |
|---|---:|---:|---:|---:|---:|
| othertest | 84 | 84 | 18 | 18 | 18 |
| plugtest 20221020_to_20230222 | 171 | 171 | 5 | 2 | 0 |
| plugtest 20230222_to_20230416 | 61 | 61 | 4 | 0 | 0 |
| plugtest 20230416_to_20240106 | 78 | 78 | 8 | 1 | 0 |
| plugtest 20240106_to_20240918 | 38 | 38 | 5 | 0 | 0 |
| plugtest 20240918_to_20250118 | 62 | 62 | 4 | 2 | 0 |
| plugtest 20250118_to_20260203 | 167 | 167 | 4 | 0 | 0 |
| plugtest 合计 | 577 | 577 | 30 | 5 | 0 |

各组输入 JSON 的 SHA-256、相邻期上下文和人工参照记录均与各自旧基线一致。对每个参考对象比较同类型面积覆盖，另列 3 m 容差结果；未新增 keep 损失。详细映射见 `REVIEW_REDUCTION_OBJECTS.csv` 和 `REVIEW_REDUCTION_RESULTS.json`。

这是从固定缓存单期产品重新执行变化检测，并非完整重新提取/测宽。othertest 的 84 条只代表这些确定输入的可比基线；用户所说当前版本完整重跑可能更多仍然成立。plugtest 的 Auto 输入使用 `auto_period_results`，不是经过 GT 修正的单期道路。其历史 46 条 GT-assisted 复核成果（keep 30 / reject 16）不与纯 Auto 数量直接比较，也不能用 GT-assisted 的 30 条保留来宣称自动召回。

## 漏检原因和尝试

完整逐项诊断见 [PLUGTEST_MISS_DIAGNOSIS.md](PLUGTEST_MISS_DIAGNOSIS.md) 及同名 JSON/CSV。25 个零覆盖对象分为：9 个没有相交的预期未匹配道路段；5 个有道路段但对期面或概率被判存在，未生成变化；3 个只有小部分同类原始候选并被有效观测、对期缺失或时序规则排除；8 个未生成宽度候选。后两类涉及的阈值与原始原因逐条保留，没有简单调高阈值或扩大容差来改变统计。

两套现有模型的补充诊断共 78 次局部推理：SAMRoad 26 次，SAM-MLoRA 52 次。未取得补足多数缺失道路的依据；这些使用参考位置的诊断不能算线上自动检出或独立验证集。局部影像控制实验把 plugtest 第一组原始区间 223 减到 207，但未恢复额外 keep，且原始区间数不能等同最终送审对象数；没有集成这个实验。

## 保留的代码修改

- `code/engine/fast_patch_verification.py`：同时报告影像无效、控制不足、描述量不足和配准不确定；控制不足不再提前返回而掩盖配准问题。对非有限、缺失或异常配准参数保持不确定，不将其作为稳定道路否决证据。原有完整稳定证据及宽度判定规则保持。
- `code/engine/fast_multitemporal.py`：仅更新 AUTO_REVISION，使撤回前的实验缓存不会被当作当前输出复用；该文件的原有时序算法没有重写。
- `resources/backend_snapshot.json`：更新源码散列，移除已撤回模块；152 个条目全部核验通过。
- `tests/check_review_uncertainty.py`：新增 6 项边界与正常 Auto 发布回归。评测脚本及诊断报告为本任务新增，生产 CLI、成果格式及测宽接口没有改变。

已撤回：`fast_review_selection.py`、`fast_auto_change.py` 中证据附加调用、`fast_gt_reconciliation.py` 中证据 WKT 投影和默认队列筛选。后两文件已恢复为任务开始时的内容。现在没有新的证据 WKT 解析路径，也不依据 truth_id、父段 temporal_state 或继承面占比隐藏任何默认复核对象。

## 验证

- 语法/导入检查通过。`check_review_uncertainty.py` 6 项、`check_fast2_structure.py` 25 项、`check_change_review.py` 19 项，共 50 项通过。
- 使用真实 ReviewSession 打开独立 othertest 结果，84 个对象均在正常队列中，首尾对象的双期预览成功；未通过审计文件冒充可恢复入口。
- 两项目七组实际变化检测重新运行完成，各组检查原人工成果和 manifest 的散列及时间戳未变化。未覆盖项目成果。
- 普通 Auto 的实际调用为 `build_fast_temporal_outputs` → `_auto_axes` → `_publish_assisted_changes(require_review=True)`；无 truth_id 的合成例及真实 Auto 重跑均验证默认复核入口。该发布函数名称含 assisted 不意味着仅用于 GT 路径。

当前保留的补丁修正审计原因传播与撤回不可靠筛选，不提供已证明的降量收益。原有时序链路仍会把邻期中心线缺失视为暂态，并可能在拆分后继承父段指标；相关缺陷列为未解决，不能声称全部审阅问题已经解决。

## 包与工作区

曾生成的 `dist/road_change_plugin-windows-x64-portable-intermediate-review-reduction-20261102.zip` 含已撤回筛选，明确为不可交付中间实验；默认 zip 已恢复到此前存在的 1016 版本。没有生成新最终包，也没有最终 Chat 审阅通过记录。
没有提交或推送。任务开始即存在的 `../road_result_evaluator/` 未改动。模型及影像只读；诊断和所有重跑输出位于插件 `_work/review_reduction_20261102/`。

下一步需要可验证的道路轴线补充/影像变化候选来源和可靠宽度观测，再解决时序局部证据问题；本轮尚未实现能同时满足降量与保留要求的方案。障碍是算法与观测能力，不是权限或等待批准。
