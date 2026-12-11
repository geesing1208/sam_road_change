"""Generate report-ready maps from saved vectors and windowed source imagery."""
from datetime import datetime
from pathlib import Path
from uuid import uuid4
import math
import html
import copy
from collections import Counter
from urllib.parse import quote

import geopandas as gpd
import numpy as np
from PIL import Image, ImageDraw
from shapely import make_valid, union_all
from shapely.geometry import box,Point

from core import (VERSION, assert_project_snapshot, dataset_files, external_output,
                  fingerprint, read_json, resolve_review_truth, safe_name, write_json)
from metrics import normalized_change_series, _truth_type_field, _normalized_truth_change_type

COLORS = {'added':'#20d177', 'removed':'#fa5055', 'width_changed':'#ffb139'}
LABELS = {'added':'新增', 'removed':'灭失', 'width_changed':'宽度变化'}


def source_inputs(project,row):
    config_path=Path(project['root'])/'project_config.json'
    config=read_json(config_path) if config_path.is_file() else {}
    root=Path(project['root']);old=Path(config.get('project_root') or root)
    def resolve(value):
        if isinstance(value,dict):value=value.get('path','')
        if not value:return ''
        path=Path(value)
        if not path.is_absolute():path=root/path
        elif old!=root and path.is_relative_to(old):path=root/path.relative_to(old)
        return str(path)
    area,before,after=row['key']
    configured=dict((str(t),p) for t,p in (config.get('area_periods') or {}).get(area,[]))
    cached=((project.get('manifest',{}).get('input_spec') or {}).get('grids') or {}).get(area,{})
    return {period:resolve(configured.get(period) or cached.get(period)) for period in (before,after)}


def image_files(value):
    if not value:raise ValueError('未找到原始遥感影像路径')
    path=Path(value)
    if not path.is_file():raise FileNotFoundError('原始影像或影像清单不存在：'+str(path))
    if path.suffix.lower()=='.txt':
        files=[]
        for text in path.read_text(encoding='utf-8-sig').splitlines():
            text=text.strip().strip('"')
            if not text or text.startswith('#'):continue
            tile=Path(text)
            if not tile.is_absolute():tile=path.parent/tile
            files.append(tile.resolve())
        if not files:raise ValueError('原始影像清单为空')
        return list(dict.fromkeys(files))
    if path.suffix.lower() not in ('.tif','.tiff','.img','.vrt','.jp2'):raise ValueError('请选择遥感影像或 TXT 影像清单')
    return [path]


def read_vector(path):
    dataset_files(path)
    frame=gpd.read_file(path)
    if frame.crs is None:raise ValueError('矢量缺少坐标系：'+str(path))
    frame=frame.loc[frame.geometry.notna() & ~frame.geometry.is_empty].copy()
    frame.geometry=frame.geometry.map(make_valid)
    return frame


def parts(geometry):
    if geometry is None or geometry.is_empty:return
    if geometry.geom_type in ('Polygon','LineString','LinearRing','Point'):
        yield geometry
    elif hasattr(geometry,'geoms'):
        for part in geometry.geoms:yield from parts(part)


def fit_bounds(bounds,width,height,padding=.07):
    x0,y0,x1,y1=map(float,bounds)
    if not all(math.isfinite(v) for v in (x0,y0,x1,y1)):raise ValueError('图件范围无效')
    cx=(x0+x1)/2;cy=(y0+y1)/2
    w=max(x1-x0,10)*(1+2*padding);h=max(y1-y0,10)*(1+2*padding)
    if w/h<width/height:w=h*width/height
    else:h=w*height/width
    return [cx-w/2,cy-h/2,cx+w/2,cy+h/2]


def raster_background(value,crs,bounds,size):
    import rasterio
    from rasterio.enums import ColorInterp, Resampling
    from rasterio.vrt import WarpedVRT
    from rasterio.transform import from_bounds
    width,height=size;canvas=np.full((height,width,3),230,dtype=np.uint8)
    covered=np.zeros((height,width),dtype=bool);sources=[];warnings=[]
    try:files=image_files(value)
    except (OSError,ValueError) as error:return Image.fromarray(canvas),[],[str(error)],0.
    for path in files:
        try:
            with rasterio.open(path) as src:
                if src.crs is None:raise ValueError('原始影像缺少坐标系')
                from rasterio.warp import transform_bounds
                projected=transform_bounds(src.crs,crs,*src.bounds,densify_pts=21)
                if not box(*projected).intersects(box(*bounds)):continue
                interp=list(src.colorinterp)
                if all(c in interp for c in (ColorInterp.red,ColorInterp.green,ColorInterp.blue)):
                    bands=[interp.index(c)+1 for c in (ColorInterp.red,ColorInterp.green,ColorInterp.blue)]
                elif src.count>=3:bands=[1,2,3]
                else:bands=[1,1,1]
                with WarpedVRT(src,crs=crs,transform=from_bounds(*bounds,width,height),width=width,height=height,
                               resampling=Resampling.bilinear,add_alpha=ColorInterp.alpha not in interp) as vrt:
                    raw=vrt.read(bands,masked=True)
                    valid=(vrt.dataset_mask()>0)&~np.any(np.ma.getmaskarray(raw),axis=0)
                    if not valid.any():continue
                    data=np.asarray(raw.filled(0),dtype=np.float32)
                    stretched=src.dtypes[0]!='uint8'
                    if stretched:
                        for i in range(3):
                            lo,hi=np.percentile(data[i][valid],[2,98])
                            data[i]=(data[i]-lo)*255/max(float(hi-lo),1.)
                    rgb=np.clip(data,0,255).astype(np.uint8).transpose(1,2,0)
                    canvas[valid]=rgb[valid];covered|=valid
                    stat=path.stat()
                    sources.append(dict(path=str(path),size=stat.st_size,mtime_ns=stat.st_mtime_ns,bands=bands,
                        display_stretch='2–98% per band' if stretched else 'native uint8',crs=str(src.crs)))
        except Exception as error:warnings.append(str(path)+'：'+str(error))
    fraction=float(covered.mean())
    if fraction==0:warnings.append('当前范围没有可用原始影像，灰底仅展示矢量')
    elif fraction<.995:warnings.append('部分范围缺少影像，空缺显示为灰色')
    return Image.fromarray(canvas),sources,warnings,fraction


def draw_geometries(image,geometries,bounds,color,width=3,fill_alpha=0):
    """Clip polygon fill, but stroke only real boundaries, never viewport cut edges."""
    w,h=image.size;x0,y0,x1,y1=bounds
    def point(xy):return ((xy[0]-x0)/(x1-x0)*w,(y1-xy[1])/(y1-y0)*h)
    viewport=box(*bounds)
    for geometry in geometries:
        for original in parts(geometry):
            visible=original.intersection(viewport)
            if visible.is_empty:continue
            if original.geom_type=='Polygon':
                if fill_alpha:
                    mask=Image.new('L',image.size,0);paint=ImageDraw.Draw(mask)
                    for part in parts(visible):
                        if part.geom_type!='Polygon':continue
                        paint.polygon([point(c) for c in part.exterior.coords],fill=fill_alpha)
                        for ring in part.interiors:paint.polygon([point(c) for c in ring.coords],fill=0)
                    image.paste(Image.new('RGB',image.size,color),mask=mask)
                outlines=original.boundary.intersection(viewport)
                for line in parts(outlines):
                    if line.geom_type in ('LineString','LinearRing'):ImageDraw.Draw(image).line([point(c) for c in line.coords],fill=color,width=width,joint='curve')
            else:
                for part in parts(visible):
                    if part.geom_type in ('LineString','LinearRing'):
                        ImageDraw.Draw(image).line([point(c) for c in part.coords],fill=color,width=width,joint='curve')
                    elif part.geom_type=='Point':
                        x,y=point(part.coords[0]);ImageDraw.Draw(image).ellipse((x-4,y-4,x+4,y+4),fill=color)


GROUPS={'03':'道路中心线提取结果','04':'道路面提取结果','05':'新增道路变化检测结果','06':'灭失道路变化检测结果','08':'道路变化检测精度评价'}


def clipped(frame,crs,domain):
    frame=frame.to_crs(crs).copy();frame.geometry=frame.geometry.intersection(domain)
    return frame.loc[~frame.geometry.is_empty].copy()


def change_frame(frame,field='change_typ'):
    frame=frame.copy();frame['_kind']=normalized_change_series(frame,field,'three')
    if not frame['_kind'].isin(COLORS).all():raise ValueError('无法识别变化类型，不能静默遗漏对象')
    return frame


def road_window(lines,domain):
    """Choose a rich view wholly inside the validation domain; no partial-coverage frames."""
    network=union_all(lines.geometry.to_numpy()).intersection(domain);nodes=Counter()
    for line in parts(network):
        if line.geom_type not in ('LineString','LinearRing'):continue
        for p in (line.coords[0],line.coords[-1]):nodes[(round(p[0],2),round(p[1],2))]+=1
    junctions=[p for p,count in nodes.items() if count>=3]
    a,b,c,d=domain.bounds;initial=min(400,c-a,(d-b)/.75)
    center=domain.representative_point()
    for scale in (1.,.8,.6,.4,.2,.1):
        w=initial*scale;h=w*.75
        if w<=0:continue
        centers=[(center.x,center.y)]+junctions
        centers.extend((x,y) for x in np.linspace(a+w/2,c-w/2,9) for y in np.linspace(b+h/2,d-h/2,9))
        candidates=[]
        for x,y in centers:
            bounds=(x-w/2,y-h/2,x+w/2,y+h/2);view=box(*bounds)
            if not domain.covers(view):continue
            length=network.intersection(view).length
            if length==0:continue
            count=sum(view.covers(Point(p)) for p in junctions)
            candidates.append(dict(bounds=bounds,score=count*200+length,junctions=count,length_m=length,domain_coverage=1.))
        if candidates:return max(candidates,key=lambda v:v['score'])
    return None


def truth_frame(row,prediction,crs,domain):
    truth=read_vector(row['truth']);field=_truth_type_field(truth,row['truth_field'])
    if not field:raise ValueError('真值类型字段无效')
    mapping=row.get('type_map') or {}
    if mapping:
        inverse={str(v).strip():k for k,v in mapping.items() if str(v).strip()}
        truth['_mapped_type']=truth[field].map(lambda v:inverse.get(str(v).strip(),v));field='_mapped_type'
    test=clipped(truth,crs,domain)
    if test.empty or not any(g.area>0 for g in test.geometry):raise ValueError('真值与验证区无有效面积交集')
    truth,info,warning=resolve_review_truth(row,prediction,truth,field)
    truth=clipped(truth,crs,domain);truth['_kind']=truth[field].map(lambda v:_normalized_truth_change_type(v,field,'three'))
    if not truth['_kind'].isin(COLORS).all():raise ValueError('真值含无法识别的类别')
    return truth,info,warning


def change_candidates(contexts,kind):
    candidates=[]
    for c in contexts:
        gt=c['truth'];support=union_all(gt.loc[gt['_kind']==kind].geometry.to_numpy()) if gt is not None else None
        for index,row in c['changes'].loc[c['changes']['_kind']==kind].iterrows():
            for n,part in enumerate(parts(row.geometry),1):
                if part.geom_type!='Polygon' or part.area<=0:continue
                ratio=part.intersection(support).area/part.area if support is not None else 0
                confirmed=c['review_verified'] or ratio>=.5
                if not confirmed:continue
                candidates.append(dict(context=c,geometry=part,index=str(index),part=n,score=part.area,
                    evidence='已应用复核保留' if c['review_verified'] else '同类GT面积对应不少于50%，仍需目视核对'))
    return sorted(candidates,key=lambda v:(-v['score'],v['context']['row']['key'],v['index'],v['part']))


def comparison_candidates(contexts):
    candidates=[]
    for c in contexts:
        if c['truth'] is None:continue
        truth=union_all(c['truth'].geometry.to_numpy());pred=union_all(c['changes'].geometry.to_numpy())
        support=union_all([truth,pred])
        if support.is_empty:continue
        shared=truth.intersection(pred).area;different=truth.symmetric_difference(pred).area
        candidates.append(dict(context=c,bounds=support.bounds,score=(shared>0 and different>0,math.sqrt(shared*different),support.area)))
    return sorted(candidates,key=lambda v:v['score'],reverse=True)


def write_browser(target,report):
    text=['<!doctype html><meta charset="utf-8"><title>五组实验结果</title><style>body{font:16px sans-serif;margin:28px}img{max-width:1100px;width:100%}section{margin:32px 0}a{color:#234}p{max-width:1100px}</style><h1>实验成果：03 / 04 / 05 / 06 / 08</h1>']
    for group,label in GROUPS.items():
        text.append('<section><h2>'+group+' '+label+'</h2>')
        items=[f for f in report['figures'] if f['group']==group]
        if not items:text.append('<p>没有生成，原因见下方记录。</p>')
        for item in items:
            uri=quote(Path(item['path']).relative_to(target).as_posix(),safe='/')
            text.append('<h3>'+html.escape(item['title'])+'</h3><a href="'+uri+'"><img loading="lazy" src="'+uri+'"></a><p>'+html.escape(item['caption'])+'</p>')
        text.append('</section>')
    text.append('<h2>缺失及核对说明</h2>')
    text.extend('<p>'+html.escape(' / '.join(e['key'])+' · '+e['kind']+'：'+e['reason'])+'</p>' for e in report['errors'])
    (target/'浏览全部图片.html').write_text(''.join(text),encoding='utf-8')


def export_figures(project,output,options=None,progress=lambda text:None):
    options=options or {};assert_project_snapshot(project)
    keys={tuple(k) for k in options.get('keys',[]) or [r['key'] for r in project['rows']]}
    rows=[r for r in project['rows'] if tuple(r['key']) in keys]
    if not rows:raise ValueError('项目没有可配图的变化对')
    width=int(options.get('panel_width',1000))
    if not 480<=width<=2000:raise ValueError('单幅图片宽度应在 480–2000 像素之间')
    size=(width,round(width*.75));target=external_output(project,output)/('五组实验成果_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:6]);target.mkdir()
    folders={k:target/(k+'_'+v) for k,v in GROUPS.items()}
    for folder in folders.values():folder.mkdir()
    report=dict(version=VERSION,project_root=project['root'],options=options,figures=[],errors=[],source_snapshot=project.get('source_snapshot',[]));contexts=[];road_choices=[];seen_periods=set();hashes={}
    def issue(key,kind,error):report['errors'].append(dict(key=key,kind=kind,reason=str(error)))
    def source_files(paths):
        result=[]
        for path in dict.fromkeys(map(str,paths)):
            if path not in hashes:hashes[path]=fingerprint(path)
            result.append(hashes[path])
        return result
    for row in rows:
        progress('准备五组成果：'+' / '.join(row['key']))
        try:
            area=read_vector(row['area']);crs=area.estimate_utm_crs()
            if area.empty or crs is None:raise ValueError('验证区为空或无法确定坐标系')
            domain=union_all(area.to_crs(crs).geometry.to_numpy());prediction=read_vector(row['predicted'])
            if row.get('manual_review_required') and not row.get('reviewed'):raise ValueError('尚未应用复核，不能把候选作为最终成果')
            from core import validate_reviewed_prediction,ReviewEvidenceUnavailable
            verified=False
            if row.get('reviewed'):
                try:validate_reviewed_prediction(row,prediction);verified=True
                except ReviewEvidenceUnavailable as error:issue(row['key'],'复核依据',error)
            raw=source_inputs(project,row);raw.update(options.get('image_overrides',{}).get('\0'.join(row['key']),{}))
            paths=list(dataset_files(row['area']))+list(dataset_files(row['predicted']))
            c=dict(row=row,crs=crs,domain=domain,changes=change_frame(clipped(prediction,crs,domain)),truth=None,review_info={},notes=[],raw=raw,paths=paths,review_verified=verified)
            c['source_label']=('复核后成果' if row.get('reviewed') else '当前检测成果')
            record=(row.get('review') or {}).get('record')
            if record and Path(record).is_file():c['paths'].append(Path(record))
            try:
                c['truth'],c['review_info'],note=truth_frame(row,prediction,crs,domain)
                if note:c['notes'].append(note)
                c['paths']+=list(dataset_files(row['truth']))
            except Exception as error:issue(row['key'],'08 GT对照',error)
            contexts.append(c)
        except Exception as error:issue(row['key'],'变化对',error);continue
        for period in row['key'][1:]:
            token=(row['key'][0],period)
            if token in seen_periods:continue
            seen_periods.add(token)
            try:
                manifest=project.get('manifest',{});entry=None;origin='自动提取成果'
                for key in ('auto_period_results','final_period_results','period_results'):
                    entry=next((e for e in manifest.get(key,[]) if str(e.get('grid'))==token[0] and str(e.get('period'))==period),None)
                    if entry is not None:
                        if key!='auto_period_results':origin='已发布道路成果（无独立自动提取快照）'
                        break
                if entry is None:raise ValueError('无该期道路线面成果')
                layers={};files=[]
                for kind in ('centerlines','surfaces'):
                    path=entry.get(kind) if origin=='自动提取成果' else (entry.get('published') or {}).get(kind) or entry.get(kind)
                    if not path:continue
                    try:layers[kind]=read_vector(path).to_crs(crs);files+=list(dataset_files(path))
                    except Exception as error:issue(row['key'],'03/04 '+period+' '+kind,error)
                if 'centerlines' not in layers or layers['centerlines'].empty:raise ValueError('中心线为空，无法选择典型道路区域')
                window=road_window(layers['centerlines'],domain)
                if window:road_choices.append(dict(context=c,period=period,layers=layers,files=files,window=window,origin=origin))
            except Exception as error:issue(row['key'],'03/04 '+period,error)
    def backgrounds(c,bounds,periods):
        images={};sources=[];notes=list(c['notes'])
        for period in dict.fromkeys(periods):
            image,records,warnings,fraction=raster_background(c['raw'].get(period,''),c['crs'],bounds,size)
            if fraction<.98:raise ValueError(period+' 原始影像覆盖不足，未输出空白或灰底实验图；'+'；'.join(warnings))
            images[period]=image;sources+=records;notes+=warnings
        return images,sources,list(dict.fromkeys(notes))
    def save(group,title,c,bounds,images,periods,contents,imagery,notes,extra=None,files=(),source_label=None):
        gap=8;canvas=Image.new('RGB',(len(images)*width+(len(images)-1)*gap,size[1]),'white');panels=[]
        index=1+sum(f['group']==group for f in report['figures']);stem=f'{group}_{index:02d}_'+title
        materials=folders[group]/'单张素材'/f'{index:02d}';materials.mkdir(parents=True)
        for i,image in enumerate(images):
            x=i*(width+gap);canvas.paste(image,(x,0));image.save(materials/(f'{i+1:02d}.png'),dpi=(300,300))
            panels.append(dict(period=periods[i],content=contents[i],bounds=bounds,crs=str(c['crs']),rect=[x,0,*size]))
        path=folders[group]/(stem+'.png');canvas.save(path,dpi=(300,300))
        source_label=source_label or c['source_label']
        info=dict(path=str(path),title=title,key=c['row']['key'],kind=group,group=group,scope=dict(name=title),size=list(canvas.size),panels=panels,warnings=notes,
            vector_sources=source_files(c['paths']+list(files)),imagery=imagery,review_truth=c['review_info'],source_label=source_label,caption=' / '.join(contents)+'。'+source_label,selection=extra or {})
        report['figures'].append(info);assert_project_snapshot(project);return info
    # 03 and 04 use exactly the same period, raw pixels and geographic extent.
    ordered=sorted(road_choices,key=lambda r:(r['origin']=='自动提取成果','surfaces' in r['layers'],r['window']['score']),reverse=True)
    road_done=False
    for choice in ordered:
        c=choice['context'];period=choice['period'];bounds=list(choice['window']['bounds'])
        try:
            bases,imagery,notes=backgrounds(c,bounds,[period]);base=bases[period]
            line=base.copy();draw_geometries(line,choice['layers']['centerlines'].geometry,bounds,'#ffd338',2)
            info=save('03','道路中心线提取结果',c,bounds,[base,line],[period]*2,['原始影像',choice['origin']+'中心线（黄色）'],imagery,notes,choice['window'],choice['files'],choice['origin'])
            if 'surfaces' in choice['layers']:
                surface=base.copy();draw_geometries(surface,choice['layers']['surfaces'].geometry,bounds,'#ffd338',2,70)
                save('04','道路面提取结果',c,bounds,[base,surface],[period]*2,['原始影像',choice['origin']+'道路面（半透明）'],imagery,notes,choice['window'],choice['files'],choice['origin'])
            else:issue(c['row']['key'],'04','选定区域没有道路面，不能伪造对应成果')
            road_done=True;break
        except Exception as error:issue(c['row']['key'],'03/04 典型区域',error)
    if not road_done:issue(['全部'],'03/04','没有可用且有影像覆盖的道路提取成果')
    for kind,group,limit in [('added','05',3),('removed','06',2)]:
        chosen=[]
        for candidate in change_candidates(contexts,kind):
            if len(chosen)>=limit:break
            c=candidate['context'];geometry=candidate['geometry'];bounds=fit_bounds(geometry.bounds,*size,padding=.22)
            view=box(*bounds)
            duplicate=False
            for old_crs,old in chosen:
                comparable=view if c['crs']==old_crs else gpd.GeoSeries([view],crs=c['crs']).to_crs(old_crs).iloc[0]
                if comparable.intersection(old).area/min(comparable.area,old.area)>.65:duplicate=True;break
            if duplicate:continue
            try:
                before,after=c['row']['key'][1:];bases,imagery,notes=backgrounds(c,bounds,[before,after]);overlay_period=after if kind=='added' else before
                overlay=bases[overlay_period].copy();frame=c['changes'].loc[c['changes']['_kind']==kind]
                draw_geometries(overlay,frame.geometry,bounds,COLORS[kind],3,60)
                number=len(chosen)+1;label=LABELS[kind]+'道路案例'+str(number)
                save(group,label,c,bounds,[bases[before],bases[after],overlay],[before,after,overlay_period],['前期影像','后期影像',('后期' if kind=='added' else '前期')+'影像叠加'+LABELS[kind]+'成果'],imagery,notes,
                    dict(object_id=candidate['index'],part=candidate['part'],evidence=candidate['evidence'],selection='按部件面积排序、重叠范围去重；未按精度筛选，影像建设状态仍需目视核实'))
                chosen.append((c['crs'],view))
            except Exception as error:issue(c['row']['key'],group+' 案例',error)
        if len(chosen)<limit:
            message=f'仅生成 {len(chosen)} 处{LABELS[kind]}案例；不足 {limit} 处，不重复凑数。' if chosen else f'未找到具有已应用复核或同类GT支持、且两期影像齐全的可靠{LABELS[kind]}案例。'
            issue(['全部'],group,message);(folders[group]/'案例说明.txt').write_text(message,encoding='utf-8')
    # GT and results share both the exact background and class colours.
    for candidate in comparison_candidates(contexts):
        c=candidate['context'];bounds=fit_bounds(candidate['bounds'],*size,padding=.12)
        try:
            period=c['row']['key'][2];bases,imagery,notes=backgrounds(c,bounds,[period]);images=[]
            for frame in (c['truth'],c['changes']):
                image=bases[period].copy()
                for kind,color in COLORS.items():draw_geometries(image,frame.loc[frame['_kind']==kind].geometry,bounds,color,3,60)
                images.append(image)
            save('08','GT与变化成果对照',c,bounds,images,[period]*2,['评价GT（沿用当前复核排除口径）','当前变化成果'],imagery,notes,
                dict(selection='优先选择同时存在重合与几何差异的区域；几何差异不等于4px容差下的误检漏检'))
            break
        except Exception as error:issue(c['row']['key'],'08 GT对照图',error)
    if not any(f['group']=='08' for f in report['figures']):issue(['全部'],'08 GT对照图','没有可用的评价真值与影像，不伪造GT')
    from core import run_evaluation
    from report_metrics import render_metrics
    evaluation_project=copy.deepcopy(project)
    for row in evaluation_project['rows']:row['enabled']=tuple(row['key']) in keys
    progress('计算08组：总体精度')
    evaluation_folder,evaluation=run_evaluation(evaluation_project,folders['08'],progress)
    source_label='复核后成果' if any(r.get('reviewed') for r in rows) else '当前发布成果'
    metric_path,payload=render_metrics(Path(evaluation_folder)/'evaluation.json',folders['08'],source_label)
    report['evaluation']=payload
    report['figures'].append(dict(path=metric_path,title='总体精度评价',key=['全部','总体'],kind='metrics',group='08',scope=dict(name='实际评价结果'),size=[1500,760],panels=[],warnings=[],caption=payload['definition']+' '+source_label))
    assert_project_snapshot(project)
    write_json(target/'配图清单.json',report);write_browser(target,report)
    (target/'图片说明.txt').write_text('03/04使用同一期同范围的原始影像，黄色细线为中心线，黄色半透明为道路面。\n05：前期、后期、后期+绿色新增；06：前期、后期、前期+红色灭失。\n08：左GT右成果；新增绿色、灭失红色、宽度变化橙色，两图同范围同比例同背景。GT采用当前评价路径及保守复核排除口径。\n影像图不嵌入冗余标题和图例，单张素材在各组子目录。精度表是本次计算报告的图片，不冒充软件界面截图。\n真实数据来源与复核状态见项目记录和清单；不存在纯自动快照时，不把当前发布成果当作纯自动结果。案例按矢量及已保存复核/GT信息选取，仍需检查影像是否体现建设或灭失，不能仅凭分类字段保证视觉语义。\n典型图仅作定性展示，精度表使用全部选定变化对，排除项及原因见评价报告，不使用选图子集计算指标。',encoding='utf-8')
    progress(f'五组整理完成：{len(report["figures"])} 张主图，含实际精度报告。')
    return str(target),report
