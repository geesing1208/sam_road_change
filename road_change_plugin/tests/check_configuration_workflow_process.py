"""GUI save -> real GIS check -> CLI auto boundary; synthetic files, no inference.

AUTO_PLUGIN_ROOT and AUTO_BACKEND_PYTHON support testing a patched portable copy.
"""
import json,os,sys,subprocess,tempfile,time
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
ROOT=Path(os.environ.get('AUTO_PLUGIN_ROOT',Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(ROOT))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings
from plugin import create_plugin
from plugin.runner import Runner
app=QApplication.instance() or QApplication([])
if os.environ.get('AUTO_BACKEND_PYTHON'):
    Runner.python_path=lambda self:Path(os.environ['AUTO_BACKEND_PYTHON'])

def wait(widget):
    deadline=time.monotonic()+90
    while (widget.browsing or widget.open_timer.isActive()) and time.monotonic()<deadline:
        app.processEvents();time.sleep(.01)
    assert not widget.browsing,'Check timed out'

with tempfile.TemporaryDirectory() as temporary:
    root=Path(temporary)/'自动范围项目';root.mkdir()
    runner=Runner();env=runner.environment();env={k:env.value(k) for k in env.keys()}
    fixture="""import sys,json,numpy as np,rasterio
from pathlib import Path
from rasterio.transform import from_origin
r=Path(sys.argv[1])
for name,x in [('scene_1',0),('scene_2',4),('scene_10',8)]:
 data=np.full((3,32,32),100,dtype='uint8');data[:,8:12,8:12]=0
 with rasterio.open(r/(name+'.tif'),'w',driver='GTiff',height=32,width=32,count=3,dtype='uint8',crs=3857,nodata=0,transform=from_origin(x,32,1,1)) as ds:ds.write(data)
(r/'project_config.json').write_text(json.dumps(dict(project_root=str(r),validation_areas=[['A','']],area_periods={'A':[]},area_truths=[],area_irmad_references={})),encoding='utf-8')
"""
    subprocess.run([str(runner.python_path()),'-B','-c',fixture,str(root)],env=env,check=True)
    preferences=QSettings(str(root/'ui.ini'),QSettings.Format.IniFormat)
    with patch('plugin.widget.QSettings',return_value=preferences):
        plugin=create_plugin();widget=plugin.create_widget()
    try:
        widget._load_project(root);wait(widget)
        page=widget.configuration;widget._show_configuration()
        page.begin_import([root/'scene_10.tif',root/'scene_2.tif',root/'scene_1.tif'])
        assert [r[1] for r in page.inputs()['periods']]==['scene_1','scene_2','scene_10']
        assert page.import_confirmation.isHidden()
        assert page.move_period(2,0)
        assert json.loads((root/'project_config.json').read_text(encoding='utf-8'))['period_order']=='input'
        page.reference.setCurrentIndex(page.reference.findData('scene_2'))
        widget._save_and_check(return_to_main=False);wait(widget)
        assert widget.checked,widget.check_note.text()
        config=json.loads((root/'project_config.json').read_text(encoding='utf-8'))
        assert config['validation_areas']==[['A','']]
        assert list((root/'01_验证区/_imported').glob('*/common.shp'))
        widget._load_project(root);wait(widget);assert widget.checked,widget.check_note.text()
        assert widget.model['areas']==[['A','']]
        data=widget._data();args=plugin._controller.build_command('all',data)
        idx=args.index('--validation-area');assert args[idx+1:idx+3]==['A','']
        executable,command=runner.command(args+['--data-check-only'])
        env['SAMROAD_PROJECT_ROOT']=str(root)
        result=subprocess.run([executable,*command],cwd=ROOT/'code',env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=90)
        assert result.returncode==0,result.stderr[-2500:]
        assert 'data-check' in result.stdout,result.stdout[-1000:]
        assert json.loads((root/'project_config.json').read_text(encoding='utf-8'))['validation_areas']==[['A','']]
        import json as _json
        reports=[]
        plugin._controller.runner.task_log.connect(lambda payload: reports.append(payload.get('event') or {}))
        real_runner=plugin._controller.runner
        command_before=real_runner.command
        real_runner.command=lambda a:command_before(a+['--data-check-only'])
        real_runner.missing_runtime=lambda profile='full':[]
        widget._save_check_and_run()
        deadline=time.monotonic()+90
        while (widget.browsing or widget.busy or widget._run_after_check is not None) and time.monotonic()<deadline:
            app.processEvents();time.sleep(.01)
        for _ in range(5):app.processEvents();time.sleep(.03)
        while widget.busy and time.monotonic()<deadline:app.processEvents();time.sleep(.01)
        assert not widget.busy and real_runner.process.exitCode()==0,widget._last_error
        # data-check-only deliberately creates no formal pipeline result; publication is outside this fixture.
        assert not widget._last_error or widget._last_error.startswith('当前成果更新失败'),widget._last_error
        checks=[e for e in reports if e.get('stage')=='data-check']
        assert checks and checks[-1]['period_orders']['A']['period_order']==['scene_10','scene_1','scene_2'],reports
        reopened=_json.loads((root/'project_config.json').read_text(encoding='utf-8'))
        assert reopened['period_sources']['A']['scene_1']['kind']=='images'
        if os.environ.get('AUTO_UI_SCREENSHOT'):
            widget.show();widget.resize(1000,760);widget._show_configuration()
            for _ in range(4):app.processEvents();time.sleep(.03)
            from PySide6.QtCore import QCoreApplication,QEvent
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
            app.processEvents()
            widget.grab().save(os.environ['AUTO_UI_SCREENSHOT'])
        print('PASS: direct import, autosave, reordered persistence, original TIF metadata, actual Qt QProcess check-to-run with frozen order and optional range. Model inference replaced with data-check-only.')
    finally:plugin.shutdown();widget.close()
