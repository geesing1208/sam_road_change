"""Render the five overall metrics shared with the desktop evaluation page."""
from pathlib import Path
import os,csv
from PIL import Image,ImageDraw,ImageFont
from core import METRIC_LABELS,read_json,write_json,display


def font(size):
    path=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/msyh.ttc'
    return ImageFont.truetype(str(path),size) if path.is_file() else ImageFont.load_default()


def metric_rows(evaluation):
    metrics=evaluation['aggregate']['metrics']
    return [dict(key=key,label=label,value=metrics.get(key),unit='px' if key=='centerline_mean_offset_px' else '%',
                 status='未评价' if metrics.get(key) is None else '已计算') for key,label in METRIC_LABELS]


def render_metrics(evaluation_path,folder,source_label):
    folder=Path(folder);evaluation=read_json(evaluation_path);rows=metric_rows(evaluation)
    payload=dict(evaluation=str(evaluation_path),rows=rows,included=len(evaluation['aggregate']['included']),
        excluded=evaluation['aggregate']['excluded'],source=source_label,
        definition='总体指标按原面积、中心线统计量汇总；位置容差 4 px。准确率采用 Precision 口径。未评价项不以零值替代。')
    write_json(folder/'08_精度指标.json',payload)
    with (folder/'08_精度指标.csv').open('w',encoding='utf-8-sig',newline='') as file:
        writer=csv.writer(file);writer.writerow(['总体指标','数值','单位','状态'])
        for r in rows:
            value=None if r['value'] is None else r['value']*(100 if r['unit']=='%' else 1)
            writer.writerow([r['label'],value,r['unit'],r['status']])
    canvas=Image.new('RGB',(1500,760),'white');d=ImageDraw.Draw(canvas)
    d.text((40,24),'道路变化检测总体精度评价',font=font(32),fill='black')
    d.text((40,78),f'纳入 {payload["included"]} 个变化对，排除 {len(payload["excluded"])} 个；位置容差 4 px',font=font(23),fill='#333333')
    for x,text in zip([40,800],['总体指标','结果']):d.text((x,140),text,font=font(25),fill='black')
    d.line((40,182,1460,182),fill='black',width=2)
    for i,r in enumerate(rows):
        y=207+i*67
        value='未评价' if r['value'] is None else display(r['value'],r['key'])+(' px' if r['unit']=='px' else '')
        d.text((40,y),r['label'].replace('(px)',''),font=font(25),fill='black')
        d.text((800,y),value,font=font(25),fill='black')
        d.line((40,y+47,1460,y+47),fill='#dddddd',width=1)
    notes=['成果口径：'+source_label,'准确率采用 Precision 口径；中心线偏移以像素（px）表示。',
           '当前为纳入变化对的总体结果。未纳入原因和计算记录见同目录评价报告。']
    for i,line in enumerate(notes):d.text((40,590+i*43),line,font=font(21),fill='#333333')
    path=folder/'08_精度评价结果.png';canvas.save(path,dpi=(300,300));return str(path),payload
