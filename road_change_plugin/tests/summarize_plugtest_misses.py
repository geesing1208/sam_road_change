"""Summarize diagnostic stage traces without changing labels or matching rules."""
from pathlib import Path
import csv,json
from collections import Counter

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'_work/review_reduction_20261102/plugtest_miss_diagnosis'


def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))


def run():
    traces={(r['pair'],r['reference_id']):r for r in read(BASE/'generation_trace.json')}
    diagnoses=read(BASE/'diagnosis.json');rows=[]
    names={'partial':'已有同类候选，但仅部分覆盖', 'width':'未生成宽度候选；测宽与类型需分别处理',
           'filtered':'同类原始候选仅小部分相交，随后被筛除',
           'no_interval':'没有与参考面相交的预期类型未匹配道路段',
           'target_present':'已有未匹配段，但对期面或概率被判定为道路存在'}
    for r in diagnoses:
        trace=traces.get((r['pair'],r['reference_id']),{})
        if r['published_same_coverage']>1e-6:category='partial'
        elif r['kind'] in ('widened','narrowed'):category='width'
        elif r['raw_same_coverage']>1e-6:category='filtered'
        elif not trace.get('intervals'):category='no_interval'
        else:category='target_present'
        row=dict(pair=r['pair'],reference_id=r['reference_id'],kind=r['kind'],category=category,
            explanation=names[category],raw_same_coverage=r['raw_same_coverage'],
            published_same_coverage=r['published_same_coverage'],raw_any_coverage=r['raw_any_coverage'],
            before_axis_3m_area=r['period_metrics'][0]['axis_3m_area'],after_axis_3m_area=r['period_metrics'][1]['axis_3m_area'],
            raw_same_reasons=';'.join(sorted({c['reason'] or '' for c in r['candidates'] if c['kind']==r['kind']})),
            generation_reasons=';'.join(sorted({c['reason'] for c in trace.get('intervals',[])})))
        rows.append(row)
    counts=Counter(r['category'] for r in rows)
    report=dict(status='goal_not_met_no_final_package',reference_count=len(rows),counts=dict(counts),
        reference_source='plugtest historical manually retained GT-assisted objects; not independent exhaustive truth',
        matching='Same-type reference-polygon area coverage. Any hit >1e-6 is partial coverage, not a successful complete detection.',
        width_taxonomy='Original BHBM=3 means generic width_changed with a full-road polygon; widened/narrowed was inferred from cached widths. No raw width candidate intersects these eight references, so relaxing width sign alone does not recover them.',
        scope='Frozen pre-GT Auto period products; six adjacent date pairs and neighbor contexts. Only a stage diagnosis, not a held-out accuracy estimate.',
        rows=rows,diagnostic_inputs=[str(BASE/n) for n in ('diagnosis.json','generation_trace.json','probability.json','model_probe/results.json','molra_probe/results.json')])
    dest=ROOT/'tests/PLUGTEST_MISS_DIAGNOSIS.json';dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    with dest.with_suffix('.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    lines=['# plugtest 逐项漏检诊断（2026-11-02）','',
        '**目标未达成，不生成最终插件包。** 30 条人工保留参照中，旧 Auto 只有 5 条发生同类部分相交，没有完整覆盖；25 条为零覆盖。撤回的降量实验没有改善这个问题。','',
        '诊断使用 GT 校正前的 Auto 单期产品与六组相邻期、前后邻期。人工成果只用于查询和评价，没有作为线上道路轴线或检测输入。未标注对象没有被当作负样本。','',
        '| 首个可定位的阻碍 | 对象数 | 可修改层及限制 |','|---|---:|---|',
        '| 无预期类型未匹配道路段与参考面相交 | 9 | 需要补足道路提取/候选轴线；放宽后端送审阈值无法创造这些道路 |',
        '| 未匹配道路段存在，但对期面或概率被认作已存在 | 5 | 变化候选生成；需要双期影像支持，不能把所有既有面一概否定 |',
        '| 同类原始候选有很小部分相交，后被筛除 | 3 | 有效观测、对期缺失和时序规则；恢复小片段不等于找回整条变化 |',
        '| 没有宽度候选 | 8 | 单期测宽质量、对应关系和宽度变化生成；大部分邻域宽度为 C 或没有观测 |','',
        '9+5+3+8=25。另 5 条已有部分覆盖。上述分组按候选生成调用链再次跟踪所得，替代此前仅依据轴线覆盖率作出的粗分类。','',
        '8 条宽度参照的源标注 BHBM=3 表示一般宽度变化，范围是完整道路面；当前 widened/narrowed 方向由缓存宽度推定，不能作为独立方向真值。这 8 条与任何方向的原始宽度候选均无相交，所以单纯合并宽度类别或调整匹配容差不能修复其漏检（可仅靠类别修正找回的数量为 0）。','',
        '同类原始候选（包含已筛除对象）只与 8/30 条参照相交；忽略类型后任意原始候选与 18/30 条相交。相交包括很小边角，不能报告为正确检测率。','',
        '| 日期对 | 原始复核 ID | 参照类型 | 同类原始覆盖 | 当前原始发布覆盖 | 阻碍 |',
        '|---|---:|---|---:|---:|---|']
    for row in rows:
        lines.append(f"| {row['pair']} | {row['reference_id']} | {row['kind']} | {row['raw_same_coverage']:.3%} | {row['published_same_coverage']:.3%} | {row['explanation']} |")
    lines += ['', '这里的覆盖为未渲染原始候选对参考面的同类面积覆盖；最终复核面覆盖见 REVIEW_REDUCTION_RESULTS.json。CSV/JSON 保留各对象的筛除原因、两期轴线覆盖与生成证据。ID 为原复核文件的零基行号，不是当前候选 ID。','',
        '补充实验：13 个参照窗口分别进行两期 SAMRoad 局部推理（26 次），以及 SAM-MLoRA 在 0.5 m、1.5 m 两种采样尺度的两期推理（52 次）。它们是利用参照定位的诊断窗口，不能算作线上自动候选或独立验证集。两套现有模型未形成补足多数漏检的依据；放大只是重采样，不会增加原影像约 1.5 m 的真实信息。','',
        '局部稳定道路参照实验在第一期对取 96 个控制窗，将已发布原始区间从 223 减至 207；保留了原有两个部分命中，另三个 keep 仍为零。该实验减少了一个明确 reject 的覆盖，但 16 是原始区间数，不能当作减少了 16 个最终复核对象；尚未集成到生产代码，也没有独立泛化验证。','',
        '仍需解决：独立于当前中心线的可靠候选来源、道路铺装/出入口变化与已有道路存在性的区分、可靠宽度观测，以及用双期证据区分漏提取和灭失。原有多期模块以第三期中心线缺失判为暂态、拆分后继承父段指标的问题也未在本轮重写；新增的利用这些指标否决送审的路径已完全撤回。','',
        '证据目录：`_work/review_reduction_20261102/plugtest_miss_diagnosis/`，包含六张双期影像对照图、generation_trace.json、diagnosis.json、probability.json、model_probe/、molra_probe/ 和 image_controls/。所有原项目文件只读，所有实验写入插件 _work。']
    dest.with_suffix('.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(dict(counts),flush=True)


if __name__=='__main__':run()
