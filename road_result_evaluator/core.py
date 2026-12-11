"""Read-only project import, isolated evaluation and explicit result exports."""
from __future__ import annotations
import copy
import hashlib
import json
import math
import re
import shutil
import traceback
from datetime import datetime
from pathlib import Path
from uuid import uuid4

VERSION = '1.0.9'
TOLERANCE = 4.0
METRIC_LABELS = [('change_recall','查全率'),('change_precision','准确率'),
    ('road_centerline_completeness','道路完整度'),('centerline_mean_offset_px','中心线偏移(px)'),
    ('change_type_accuracy','变化类型正确率')]

def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def clean(value):
    if isinstance(value, dict):return {str(k):clean(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):return [clean(v) for v in value]
    if hasattr(value,'item'):return clean(value.item())
    if isinstance(value,float) and not math.isfinite(value):return None
    return value

def write_json(path,value):
    path=Path(path);temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(clean(value),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    temporary.replace(path)

def safe_name(value):
    value=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',str(value)).strip(' .')
    return (value[:70] or 'unnamed')+'_'+hashlib.sha256(str(value).encode()).hexdigest()[:6]

def fingerprint(path):
    path=Path(path);digest=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    return dict(path=str(path),size=path.stat().st_size,sha256=digest.hexdigest())

def dataset_files(path):
    path=Path(path)
    if not path.is_file():raise FileNotFoundError(f'找不到文件：{path}')
    if path.suffix.lower()!='.shp':return [path]
    required=[path.with_suffix(s) for s in ('.shp','.shx','.dbf','.prj')]
    missing=[str(p) for p in required if not p.is_file()]
    if missing:raise FileNotFoundError('SHP 配套文件缺失：'+'；'.join(missing))
    return required+[p for s in ('.cpg','.sbn','.sbx','.qix','.shp.xml') if (p:=path.with_suffix(s)).is_file()]

def external_output(project,directory):
    if not str(directory).strip():raise ValueError('请选择输出文件夹。')
    directory=Path(directory).expanduser().resolve();root=Path(project['root']).resolve()
    if directory==root or directory.is_relative_to(root):
        raise ValueError('请选择原项目文件夹以外的输出位置，原项目保持只读。')
    directory.mkdir(parents=True,exist_ok=True)
    return directory

def assert_project_snapshot(project):
    """Never combine an open window's review metadata with a later rerun."""
    for saved in project.get('source_snapshot', []):
        path=Path(saved['path'])
        actual=fingerprint(path)['sha256'] if path.is_file() else None
        if actual!=saved['sha256']:
            raise ValueError('原项目在打开后已重跑、复核或修改配置，请重新打开项目后评价；未使用旧复核记录计算新成果。')
    state_path=Path(project['root'])/'_work/project_state.json'
    if state_path.is_file() and read_json(state_path).get('status') in ('running','queued'):
        raise ValueError('原项目仍在处理，请等待任务结束并应用复核后重新打开项目。')

def load_project(folder):
    root=Path(folder).expanduser().resolve()
    candidates=[root/'_work/current/pipeline_result.json',root/'pipeline_result.json']
    manifest_path=next((p for p in candidates if p.is_file()),None)
    if manifest_path is None:raise FileNotFoundError('未找到 _work/current/pipeline_result.json，请选择项目根目录。')
    snapshot=[]
    for path in (manifest_path,root/'project_config.json',root/'_work/project_state.json'):
        snapshot.append(dict(path=str(path),sha256=fingerprint(path)['sha256'] if path.is_file() else None))
    manifest=read_json(manifest_path)
    config=read_json(root/'project_config.json') if (root/'project_config.json').is_file() else {}
    old_root=Path(manifest.get('project_root') or config.get('project_root') or root)
    def resolve(value):
        if isinstance(value,dict):value=value.get('path','')
        if not value:return ''
        path=Path(str(value)).expanduser()
        if not path.is_absolute():return str((root/path).resolve())
        if old_root!=root and path.is_relative_to(old_root):return str(root/path.relative_to(old_root))
        return str(path)
    def remap(value):
        if isinstance(value,dict):return {k:remap(v) for k,v in value.items()}
        if isinstance(value,list):return [remap(v) for v in value]
        if isinstance(value,str) and Path(value).is_absolute():return resolve(value)
        return value
    manifest=remap(manifest)
    spec=manifest.get('input_spec') or {}
    truths={(str(a),str(b),str(c)):resolve(p) for a,b,c,p in config.get('area_truths',[])}
    areas={str(a):resolve(p) for a,p in config.get('validation_areas',[])}
    periods=manifest.get('final_period_results') or manifest.get('period_results') or []
    auto=manifest.get('auto_period_results') or []
    rows=[]
    for e in manifest.get('change_results',[]):
        key=tuple(str(e.get(k,'')) for k in ('grid','before_period','after_period'))
        published=e.get('published') or {};review=e.get('manual_review') or {}
        predicted=resolve(published.get('changes') or (e.get('layers') or {}).get('changes') or e.get('road_changes'))
        cached_truth=(spec.get('truths') or {}).get('\0'.join(key)) or (spec.get('truths') or {}).get('\0'.join(key[1:]))
        truth=truths.get(key,resolve(cached_truth or e.get('truth') or e.get('truth_path')))
        area=areas.get(key[0],resolve((manifest.get('validation_areas') or {}).get(key[0]) or e.get('validation_area')))
        image=''
        for period in auto+periods:
            if (str(period.get('grid')),str(period.get('period')))!=(key[0],key[1]):continue
            payload={}
            result=resolve(period.get('result'))
            if result and Path(result).is_file():payload=remap(read_json(result))
            value=resolve(period.get('road_probability') or payload.get('road_probability'))
            if value and Path(value).is_file():image=value;break
        if not image:
            entries=(config.get('area_periods') or {}).get(key[0],[])
            raw=next((resolve(p) for t,p in entries if str(t)==key[1]),'')
            if raw and Path(raw).suffix.lower() in ('.tif','.tiff','.img','.vrt','.jp2'):image=raw
            elif raw and Path(raw).is_file() and Path(raw).suffix.lower()=='.txt':
                paths=[s.strip() for s in Path(raw).read_text(encoding='utf-8-sig').splitlines() if s.strip()]
                if len(paths)==1:image=str((Path(raw).parent/paths[0]).resolve())
        rows.append(dict(key=list(key),enabled=True,predicted=predicted,truth=truth,area=area,image=image,
            truth_field=e.get('truth_type_field') or manifest.get('truth_type_field') or 'BHBM',
            type_map=e.get('truth_value_map') or manifest.get('truth_value_map') or {},
            reviewed=bool(review),review=review,review_policy='reviewed',
            audit=resolve(str(Path(e['output'])/'gt_assisted_audit.gpkg')) if e.get('output') else '',
            audit_layer=e.get('review_audit_layer') or 'changes',
            ground_truth_used=bool(e.get('ground_truth_used')),status=e.get('status',''),
            manual_review_required=bool(e.get('manual_review_required') or (e.get('automatic') or {}).get('manual_review_required')),
            products={**published,'changes':predicted}))
    if not rows:raise ValueError('项目清单没有变化对。')
    project=dict(root=str(root),manifest_path=str(manifest_path),manifest=manifest,rows=rows,version=VERSION,source_snapshot=snapshot)
    assert_project_snapshot(project)
    return project

class ReviewEvidenceUnavailable(ValueError):
    """Applied review evidence cannot be read or verified."""


def validate_reviewed_prediction(row,predicted):
    """Bind the evaluation to the applied decisions, not a draft/current pointer."""
    import geopandas as gpd
    from shapely import union_all
    review=row['review'];record_path=Path(review.get('record') or '');original_path=Path(review.get('original') or '')
    if not record_path.is_file() or not original_path.is_file():
        raise ReviewEvidenceUnavailable('复核依据缺失')
    try:
        record=read_json(record_path);original=gpd.read_file(original_path)
    except Exception as error:
        raise ReviewEvidenceUnavailable('复核依据无法读取：'+str(error)) from error
    if not isinstance(record,dict):raise ReviewEvidenceUnavailable('复核记录格式无效')
    decisions=record.get('decisions') or {}
    if not isinstance(decisions,dict) or set(decisions)!={str(i) for i in range(len(original))} or any(v not in ('keep','reject') for v in decisions.values()):
        raise ReviewEvidenceUnavailable('复核判断不完整或与原始候选条目不一致')
    if original.crs is None or 'change_typ' not in original:
        raise ReviewEvidenceUnavailable('复核原始候选缺少坐标系或变化类型')
    kept=original.iloc[[i for i in range(len(original)) if decisions[str(i)]=='keep']].to_crs(predicted.crs)
    if len(kept)!=len(predicted):
        raise ValueError('正式变化成果与已应用复核记录不一致，请重新打开项目或核对选择的成果版本。')
    for kind in set(kept.get('change_typ',[]))|set(predicted.get('change_typ',[])):
        expected=union_all(kept.loc[kept.change_typ==kind].geometry)
        actual=union_all(predicted.loc[predicted.change_typ==kind].geometry)
        if not expected.equals(actual):
            raise ValueError('正式变化几何或类型与已应用复核记录不一致，不能混用不同轮次成果。')
    return record

def resolve_review_truth(row,predicted,truth,field):
    """Share conservative applied-review truth between metrics and figures."""
    from reviewed_truth import confirmed_truth_filter,apply_truth_filter
    review_info={};review_warning=''
    if row['review_policy']=='reviewed' and row.get('reviewed'):
        review=copy.deepcopy(row['review'])
        try:
            record=validate_reviewed_prediction(row,predicted)
        except ReviewEvidenceUnavailable as error:
            record=None;review_warning=str(error)
        if record is not None:
            try:
                review_filter,filter_source=confirmed_truth_filter(record,review)
                filtered,review_info=apply_truth_filter(truth,review_filter,field)
                truth=filtered
                review_info={**review_info,'filter_source':filter_source}
            except Exception as error:
                review_warning=str(error)
        if review_warning:
            review_warning='无法确认真值否定记录，全部按未被否定参与评价：'+review_warning
            review_info=dict(filter_source='unconfirmed_no_exclusions',original_feature_count=len(truth),
                effective_feature_count=len(truth),excluded_feature_count=0,partially_excluded_feature_count=0,
                excluded_truth_ids=[],partially_excluded_truth_ids=[],warning=review_warning)
    return truth,review_info,review_warning


def grid_from_image(path):
    import rasterio
    with rasterio.open(path) as dataset:
        if dataset.crs is None:raise ValueError('影像缺少坐标系。')
        transform=dataset.transform
        if abs(transform.a*transform.e-transform.b*transform.d)<1e-15:raise ValueError('影像坐标变换无效。')
        return dataset.crs,transform,dataset.shape,dataset.bounds

def evaluate_pair(row):
    import geopandas as gpd
    from metrics import evaluate_changes,evaluate_fast_assisted_centerline_metrics,_clip_frame,_polygon_union,_truth_type_field,_normalized_truth_change_type,normalized_change_series
    result=dict(key=row['key'],status='excluded',reason='',metrics={},provenance={},review_policy=row['review_policy'])
    if row.get('status') in ('stale','failed'):raise ValueError('该变化对成果被原项目标记为过期或失败，请选择已完成成果。')
    if row.get('manual_review_required') and not row.get('reviewed'):
        raise ValueError('该变化对尚未应用人工复核，不能把空发布层当作最终成果。')
    for name in ('predicted','truth','area','image'):
        if not row.get(name):raise ValueError(f'未配置 {dict(predicted="变化成果",truth="真值",area="验证区",image="参考影像")[name]}')
        dataset_files(row[name])
    predicted=gpd.read_file(row['predicted']);truth=gpd.read_file(row['truth']);area=gpd.read_file(row['area'])
    for name,frame in [('成果',predicted),('真值',truth),('验证区',area)]:
        if frame.crs is None:raise ValueError(name+'缺少坐标系。')
    if area.empty:raise ValueError('验证区没有有效要素。')
    if truth.empty:raise ValueError('真值文件为空，不能作为有效评价依据。')
    if 'change_typ' not in predicted:raise ValueError('成果缺少 change_typ 变化类型字段。')
    if normalized_change_series(predicted,'change_typ','three').isna().any():raise ValueError('变化成果含无法识别的类型，请核对 change_typ 字段。')
    field=_truth_type_field(truth,row['truth_field'])
    if not field:raise ValueError('真值类型字段不存在，请指定字段。')
    values=row.get('type_map') or {}
    if values:
        inverse={str(v).strip():k for k,v in values.items() if str(v).strip()}
        truth=truth.copy();truth['_mapped_type']=truth[field].map(lambda v:inverse.get(str(v).strip(),v));field='_mapped_type'
    unknown=truth[field].map(lambda v:_normalized_truth_change_type(v,field,'three')).isna()
    if unknown.any():raise ValueError(f'真值中有 {int(unknown.sum())} 个无法识别的变化类型，请核对字段或类型映射。')
    image_crs,transform,shape,bounds=grid_from_image(row['image'])
    domain=_polygon_union(area.to_crs(truth.crs))
    clipped=_clip_frame(truth,domain)
    if clipped.empty:raise ValueError('真值与验证区无有效交集；该变化对排除出总体评价。')
    # Do not silently rasterize only one tile of a multi-tile region.
    from shapely.geometry import box
    image_domain=box(*bounds)
    relevant=_polygon_union(clipped.to_crs(image_crs))
    clipped_prediction=_clip_frame(predicted.to_crs(truth.crs),domain)
    if not clipped_prediction.empty:
        relevant=relevant.union(_polygon_union(clipped_prediction.to_crs(image_crs)))
    if not image_domain.buffer(max(abs(transform.a),abs(transform.e))*2).covers(relevant):
        raise ValueError('参考影像范围未覆盖待评价道路，请选择本区域完整影像或完整概率栅格。')
    original_truth=truth
    truth,review_info,review_warning=resolve_review_truth(row,predicted,truth,field)
    if row['review_policy']=='reviewed' and row.get('reviewed'):
        if _clip_frame(truth,domain).empty:raise ValueError('复核排除后无有效真值；该变化对排除出总体评价。')
    rows,metadata=evaluate_changes(predicted,truth,area,field,5.,class_mode='three',
        truth_extent=original_truth,position_grid=(image_crs,transform),position_tolerance_px=TOLERANCE)
    metrics=rows[0]
    metrics.update(evaluate_fast_assisted_centerline_metrics(predicted,truth,truth_type_field=field,
        image_crs=image_crs,image_transform=transform,image_shape=shape,validation_area=area,centerline_match_tolerance_px=TOLERANCE))
    accuracy=metrics.get('type_judgment_accuracy')
    metrics['change_type_accuracy']=min(1.,max(0.,accuracy)) if isinstance(accuracy,(int,float)) and math.isfinite(accuracy) else None
    # Metres are a conversion of this pixel estimator only when the image grid
    # is projected, orthogonal and isotropic. Never substitute another estimator.
    from pyproj import CRS
    crs=CRS(image_crs);sx=math.hypot(transform.a,transform.d);sy=math.hypot(transform.b,transform.e)
    orthogonal=abs(transform.a*transform.b+transform.d*transform.e)<=max(sx*sy,1e-12)*1e-6
    metres=sx*crs.axis_info[0].unit_conversion_factor if crs.is_projected and orthogonal and math.isclose(sx,sy,rel_tol=1e-5) else None
    offset=metrics.get('centerline_mean_offset_px')
    metrics['centerline_mean_offset_m']=offset*metres if offset is not None and metres is not None else None
    reason=metrics.get('centerline_offset_reason','')
    if review_warning:reason+='；'+review_warning
    if metres is None:reason+='；影像不是等尺度米制投影网格，仅报告像素偏移，避免错误换算。'
    inputs={name:[fingerprint(f) for f in dataset_files(row[name])] for name in ('predicted','truth','area')}
    stat=Path(row['image']).stat();inputs['image']=dict(path=row['image'],size=stat.st_size,mtime_ns=stat.st_mtime_ns,
        crs=str(image_crs),transform=list(transform)[:6],shape=shape)
    if row.get('reviewed') and Path(row['review'].get('record','')).is_file():inputs['review']=fingerprint(row['review']['record'])
    if row['review_policy']=='reviewed' and row.get('reviewed') and not review_warning:
        original_path=row['review'].get('original','')
        if Path(original_path).is_file():inputs['review_original']=[fingerprint(f) for f in dataset_files(original_path)]
    return dict(key=row['key'],status='completed',reason=reason,metrics=clean(metrics),classes=clean(rows),
        provenance=inputs,metadata=clean(metadata),review_policy=row['review_policy'],review_truth=review_info,
        counts=dict(predicted=len(predicted),truth=len(original_truth),effective_truth=len(truth)),
        ground_truth_assisted=row.get('ground_truth_used',False),metres_per_pixel=metres)

def aggregate(results):
    included=[r for r in results if r['status']=='completed'];rows=[r['metrics'] for r in included]
    def total(key):return sum(float(r.get(key) or 0.) for r in rows)
    def ratio(a,b):return min(1.,max(0.,total(a)/total(b))) if total(b)>0 else None
    output=dict(change_recall=ratio('position_covered_truth_m2','truth_support_m2'),
        change_precision=ratio('position_supported_prediction_m2','predicted_support_m2'),
        change_type_accuracy=ratio('correctly_classified_m2','detected_truth_m2'))
    for key,n,d in [('road_centerline_completeness','covered_truth_centerline_length_px','truth_centerline_length_px'),
                    ('centerline_mean_offset_px','centerline_offset_integral_px2','predicted_centerline_length_px')]:
        output[key]=total(n)/total(d) if total(d)>0 and all(r.get(n) is not None and r.get(d) is not None for r in rows) else None
    eligible=[r for r in included if (r['metrics'].get('predicted_centerline_length_px') or 0)>0]
    output['centerline_mean_offset_m']=(sum(r['metrics']['centerline_offset_integral_px2']*r['metres_per_pixel'] for r in eligible)/
        sum(r['metrics']['predicted_centerline_length_px'] for r in eligible)) if eligible and all(r['metres_per_pixel'] is not None for r in eligible) else None
    output['centerline_matched_prediction_fraction']=ratio('predicted_centerline_length_px','centerline_total_prediction_length_px')
    return dict(metrics=output,included=[r['key'] for r in included],excluded=[dict(key=r['key'],reason=r['reason']) for r in results if r['status']!='completed'],
        reason='总体仅包含成功评价的所选变化对；面积/长度加权，不是百分比平均。缺失的中心线统计不以零值替代。')

def display(value,key):
    if value is None:return '—'
    if key in ('change_recall','change_precision','change_type_accuracy','road_centerline_completeness','centerline_matched_prediction_fraction'):
        return f'{min(1.,max(0.,value)):.2%}'
    return f'{value:.3f}'

def export_excel(report,path):
    from openpyxl import Workbook
    from openpyxl.styles import Font,PatternFill,Alignment
    book=Workbook();sheet=book.active;sheet.title='总体精度'
    sheet.append(['范围','纳入变化对','排除变化对']+[label for _,label in METRIC_LABELS])
    result=report['aggregate']
    sheet.append(['总体',len(result['included']),len(result['excluded'])]+[result['metrics'].get(key) for key,_ in METRIC_LABELS])
    if result['excluded']:
        exclusions=book.create_sheet('未纳入原因');exclusions.append(['验证区','前期','后期','原因'])
        for item in result['excluded']:exclusions.append(list(item['key'])+[item['reason']])
    provenance=book.create_sheet('数据依据');provenance.append(['验证区','前期','后期','数据','路径','SHA256 / 说明'])
    for r in report['results']:
        for kind,value in r.get('provenance',{}).items():
            for item in value if isinstance(value,list) else [value]:provenance.append(r['key']+[kind,item.get('path'),item.get('sha256') or json.dumps(item,ensure_ascii=False)])
    notes=book.create_sheet('指标说明')
    for line in METHOD_NOTES.splitlines():notes.append([line])
    for result in report['results']:
        if result.get('reason'):notes.append([' / '.join(result['key'])+'：'+result['reason']])
    for ws in book:
        ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
        for cell in ws[1]:cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='214E72')
        for column in ws.columns:
            letter=column[0].column_letter;ws.column_dimensions[letter].width=min(70,max(16,max(len(str(c.value or '')) for c in column[:80])+2))
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment=Alignment(vertical='top',wrap_text=True)
                header=str(ws.cell(1,cell.column).value)
                if isinstance(cell.value,str):cell.data_type='s'
                if isinstance(cell.value,(int,float)) and any(s in header for s in ('查全率','查准率','完整度','准确率','正确率','比例')):cell.number_format='0.00%'
                elif isinstance(cell.value,float):cell.number_format='0.000'
    book.save(path)

METHOD_NOTES='''道路成果精度评价工具 1.0.9
真值否定保护：仅采用能核实的已应用否定记录；记录缺失、损坏或排除范围不明确时，全部真值按未被否定参与评价，并列明原因。新真值中对应不上的对象保持原样。
变化查全率：在 4 px 位置容差内被预测覆盖的真值面积 / 原有效真值面积。
准确率（Precision）：在 4 px 位置容差内获得真值支持的预测面积 / 原预测面积。
变化道路完整度：新增/灭失真值骨架在 4 px 内被同类预测覆盖的比例；不是全图道路网完整度。
中心线偏移：新增/灭失同类道路双向对应段的距离，按像素弧长加权；超过 4 px 的已匹配偏移仍计入。
匹配预测线比例保存在计算记录中；未匹配道路不被当成零偏移。宽度变化不参与中心线指标。
米制偏移仅对等尺度投影像素进行换算；地理坐标或非等尺度网格保留 px，并解释不可换算原因。
总体按原面积、中心线统计量汇总。异常变化对明确排除，不暗中作为零分加入。
复核口径：按保存的复核记录排除被明确否定的关联真值；原始真值口径不做该排除。
不同来源成果的评价用途按项目记录区分，原始来源标记保留。
原项目只读；本工具不重跑推理、测宽、变化检测，不修改复核判断。
界面、Excel 和报告材料共用 evaluation.json 中同一份结果。'''

def run_evaluation(project,output,progress=lambda text:None):
    assert_project_snapshot(project)
    base=external_output(project,output);job=base/('评价_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:6]);job.mkdir()
    rows=[copy.deepcopy(r) for r in project['rows'] if r.get('enabled',True)]
    if not rows:raise ValueError('请至少选择一个变化对。')
    write_json(job/'evaluation_config.json',dict(project_root=project['root'],rows=rows,version=VERSION,source_snapshot=project.get('source_snapshot',[])))
    results=[]
    for i,row in enumerate(rows):
        progress(f'{i+1}/{len(rows)}  '+ ' / '.join(row['key']))
        try:result=evaluate_pair(row)
        except Exception as error:
            result=dict(key=row['key'],status='excluded',reason=str(error),metrics={},review_policy=row['review_policy'],provenance={},traceback=traceback.format_exc())
        assert_project_snapshot(project)
        results.append(result)
        write_json(job/'progress.json',dict(completed=len(results),total=len(rows),results=results))
    report=dict(version=VERSION,created_at=datetime.now().astimezone().isoformat(),project_root=project['root'],source_snapshot=project.get('source_snapshot',[]),results=results,
        aggregate=aggregate(results),areas={a:aggregate([r for r in results if r['key'][0]==a]) for a in sorted({r['key'][0] for r in results})})
    write_json(job/'evaluation.json',report);export_excel(report,job/'精度评价.xlsx')
    (job/'指标说明.txt').write_text(METHOD_NOTES,encoding='utf-8-sig')
    progress(f'完成：纳入 {len(report["aggregate"]["included"])} 对，排除 {len(report["aggregate"]["excluded"])} 对。')
    return str(job),report

def copy_results(project,output,include_roads=True,include_temporal=True,progress=lambda text:None):
    assert_project_snapshot(project)
    base=external_output(project,output);target=base/('报告材料_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:6]);target.mkdir()
    manifest=project['manifest'];selected=[r for r in project['rows'] if r.get('enabled',True)];tasks=[]
    if not selected:raise ValueError('请先选择变化对。')
    periods=set();areas=set()
    for row in selected:
        grid,before,after=row['key'];areas.add(grid);periods.update(((grid,before),(grid,after)))
        folder=target/safe_name(grid)/f'{safe_name(before)}_to_{safe_name(after)}'
        tasks.append((row['predicted'],folder/'变化成果'/Path(row['predicted']).name))
        for key,value in row.get('products',{}).items():
            if key in ('road_change','change','preview') and isinstance(value,str) and Path(value).suffix.lower() in ('.png','.jpg','.jpeg') and Path(value).is_file():tasks.append((value,folder/'图件'/Path(value).name))
    if include_roads:
        for entry in manifest.get('final_period_results') or manifest.get('period_results',[]):
            if (str(entry.get('grid')),str(entry.get('period'))) not in periods:continue
            for key in ('centerlines','surfaces','width_segments'):
                value=(entry.get('published') or {}).get(key) or entry.get(key)
                if value:tasks.append((value,target/safe_name(entry['grid'])/'单期道路'/safe_name(entry['period'])/(key+Path(value).suffix)))
    if include_temporal:
        for entry in manifest.get('temporal_results',[]):
            if str(entry.get('grid')) not in areas:continue
            for key in ('life_shp','observations_shp','events_shp','event_parts_shp','width_evolution'):
                value=(entry.get('published') or {}).get(key) or entry.get(key)
                if value:tasks.append((value,target/safe_name(entry['grid'])/'长时序'/(key+Path(value).suffix)))
    # Validate every requested dataset before copying any content.
    resolved=[(str(source),dest,dataset_files(source)) for source,dest in tasks]
    records=[]
    for source,dest,files in resolved:
        progress('复制：'+str(dest.relative_to(target)));dest.parent.mkdir(parents=True,exist_ok=True)
        for file in files:
            suffix=file.name[len(Path(source).stem):]
            copied=dest.with_name(dest.stem+suffix)
            shutil.copy2(file,copied);record=fingerprint(file)
            if fingerprint(copied)['sha256']!=record['sha256']:raise IOError('复制校验失败：'+str(file))
            records.append(dict(source=record,destination=str(copied.relative_to(target))))
    assert_project_snapshot(project)
    write_json(target/'复制清单.json',dict(project=project['root'],selected=[r['key'] for r in selected],files=records))
    return str(target),len(records)
