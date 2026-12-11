"""Real Qt process + real synthetic GIS checks, mocked model/environment, no inference."""
import json,os,sys,subprocess,tempfile,time
from pathlib import Path
from unittest.mock import patch
sys.stdout.reconfigure(encoding='utf8');sys.stderr.reconfigure(encoding='utf8')
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
ROOT=Path(os.environ.get('AUTO_PLUGIN_ROOT',r'C:\Users\zhoum\geesing\sam_road_change\road_change_plugin'))
sys.path.insert(0,str(ROOT))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings
from plugin import create_plugin
from plugin.runner import Runner
from plugin.project_state import ProjectState
app=QApplication.instance() or QApplication([])
if os.environ.get('AUTO_BACKEND_PYTHON'):Runner.python_path=lambda self:Path(os.environ['AUTO_BACKEND_PYTHON'])

def wait(w,running=False):
    deadline=time.monotonic()+100
    while (w.browsing or w.open_timer.isActive() or (running and w.busy)) and time.monotonic()<deadline:
        app.processEvents();time.sleep(.01)
    assert not w.browsing and (not running or not w.busy),'process timeout'
    for _ in range(4):app.processEvents();time.sleep(.02)

with tempfile.TemporaryDirectory() as temporary:
    root=Path(temporary)/'project';root.mkdir()
    runner=Runner();environment=runner.environment();env={k:environment.value(k) for k in environment.keys()}
    fixture='''import sys,json,numpy as np,rasterio
from pathlib import Path
from rasterio.transform import from_origin
r=Path(sys.argv[1])
for name,x in [('scene_1',0),('scene_2',4),('scene_10',8)]:
 data=np.full((3,32,32),100,dtype='uint8');data[:,8:12,8:12]=0
 with rasterio.open(r/(name+'.tif'),'w',driver='GTiff',height=32,width=32,count=3,dtype='uint8',crs=3857,nodata=0,transform=from_origin(x,32,1,1)) as ds:ds.write(data)
(r/'project_config.json').write_text(json.dumps(dict(project_root=str(r),validation_areas=[['A','']],area_periods={'A':[]},area_truths=[],area_irmad_references={})),encoding='utf8')
'''
    subprocess.run([str(runner.python_path()),'-B','-c',fixture,str(root)],env=env,check=True)
    wrapper=Path(temporary)/'backend_fixture.py'
    wrapper.write_text('''import sys,json
from pathlib import Path
code=Path(sys.argv.pop(1));mode=sys.argv.pop(1);sys.path.insert(0,str(code))
import user_pipeline as p
import app.preflight_gate as g
import app.reference_selection as r
counts=dict(runtime=0,validation=0,spatial=0,selection=0)
def runtime(args,out):
 counts['runtime']+=1
 if mode=='failure':raise ValueError('synthetic runtime failure')
 return dict(cuda_available=False,output_free_bytes=100000000000)
p.check_runtime_environment=runtime
original=p.validation_batch_inputs
def validation(args):counts['validation']+=1;return original(args)
p.validation_batch_inputs=validation
original_report=p.build_preflight_report
def report(*args,**kw):counts['spatial']+=1;return original_report(*args,**kw)
p.build_preflight_report=report
def select(data,**kw):
 counts['selection']+=1
 refs={a:next(row[1] for row in data['periods'] if row[0]==a) for a,_ in data['areas']}
 return dict(issues=[],area_irmad_references=refs,reference_selections={a:dict(period=t,method='synthetic') for a,t in refs.items()})
r.recommend=select
def checked(*args,**kwargs):
 assert counts==dict(runtime=1,validation=1,spatial=1,selection=1),counts
 p.emit('complete',stage='synthetic-after-preflight',counts=counts,period_order=list(args[1]['A']))
 raise SystemExit(0)  # Deliberately stop BEFORE extraction, output generation or inference.
p._task_input_spec=checked
p.main()
''',encoding='utf8')
    preferences=QSettings(str(root/'ui.ini'),QSettings.Format.IniFormat)
    with patch('plugin.widget.QSettings',return_value=preferences):plugin=create_plugin();w=plugin.create_widget()
    c=plugin._controller;r=c.runner
    r.missing_runtime=lambda profile='fast':[]
    mode=['cancel']
    original_command=r.command
    def command(args):
        program,arguments=original_command(args)
        return program,['-u',str(wrapper),str(ROOT/'code'),mode[0],*arguments[2:]]
    r.command=command
    events=[];c.task_log.connect(lambda payload:events.append(payload.get('event') or {}))
    try:
        w._load_project(root);wait(w)
        p=w.configuration;p.begin_import([root/'scene_10.tif',root/'scene_2.tif',root/'scene_1.tif']);p.move_period(2,0)
        assert not list((root/'01_验证区').glob('_imported/*/common.shp')),'opening/import triggered GIS'
        assert not r.running and not w.checked and not w.check_note.text(),w.check_note.text()
        sentinel=ProjectState(root).current/'old-result.txt';sentinel.parent.mkdir(parents=True,exist_ok=True);sentinel.write_text('preserve')
        c.preflight_ready.disconnect(w._preflight_ready)
        cancelled=[]
        def cancel_ready(payload):cancelled.append(payload);c.cancel()
        c.preflight_ready.connect(cancel_ready)
        w._save_check_and_run();wait(w,True)
        assert cancelled and sentinel.read_text()=='preserve'
        assert not json.loads((root/'project_config.json').read_text())['area_irmad_references']
        assert c._pending_preflight is None and c._project_lock is None
        c.preflight_ready.disconnect(cancel_ready);c.preflight_ready.connect(w._preflight_ready)
        mode[0]='failure';w._save_check_and_run();wait(w,True)
        assert sentinel.read_text()=='preserve'
        assert 'synthetic runtime failure' in w._last_error,w._last_error
        assert c._project_lock is None
        mode[0]='success';w._save_check_and_run();wait(w,True)
        completed=[e for e in events if e.get('stage')=='synthetic-after-preflight']
        assert completed and completed[-1]['counts']==dict(runtime=1,validation=1,spatial=1,selection=1),events[-10:]
        assert completed[-1]['period_order']==['scene_10','scene_1','scene_2']
        assert not sentinel.exists(),'approved run did not perform expected preparation'
        config=json.loads((root/'project_config.json').read_text(encoding='utf8'))
        assert config['validation_areas']==[['A','']] and config['area_irmad_references']=={'A':'scene_10'}
        assert config['period_sources']['A']['scene_1']['kind']=='images'
        # The fake backend exits before producing formal products: publication error is expected.
        assert not w._last_error or w._last_error.startswith('当前成果更新失败'),w._last_error
        print('PASS: real QProcess cancellation/failure retain old outputs; approval starts once; real GIS validation/coverage once; synthetic reference selection once; order and TIF metadata persisted. No model inference.')
        if os.environ.get('AUTO_UI_SCREENSHOT'):
            w._show_configuration();w.show();w.resize(1000,760);app.processEvents()
            from PySide6.QtCore import QCoreApplication,QEvent
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
            for _ in range(4):app.processEvents();time.sleep(.04)
            w.grab().save(os.environ['AUTO_UI_SCREENSHOT'])
    finally:
        plugin.shutdown();w.busy=False;w._preflight_active=False;w.close()
