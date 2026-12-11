"""Move the distribution to an unrelated path and evaluate with no Python PATH."""
from pathlib import Path
import hashlib,json,os,shutil,subprocess,sys,tempfile,zipfile
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
import core

bundle=root/'dist/RoadResultEvaluator'
for name in ('requirements-lock.txt','README.md','METRICS_PROVENANCE.json'):
    shutil.copy2(root/name,bundle/name)
shutil.copy2(root/'README.md',bundle/'使用说明.txt')
destination=Path(tempfile.mkdtemp(prefix='RoadEval_'))/'独立评价程序'
shutil.copytree(bundle,destination)
env={k:v for k,v in os.environ.items() if not k.startswith(('PYTHON','CONDA'))}
env['PATH']=str(Path(os.environ['SystemRoot'])/'System32')
source=Path(sys.argv[1]).resolve();output=root/'_work/relocated_validation'
process=subprocess.run([str(destination/'RoadResultEvaluator.exe'),'--evaluate','--project',str(source),'--output',str(output),'--first','2'],
    cwd=destination.parent,env=env,capture_output=True,timeout=90,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
if process.returncode:raise RuntimeError(f'Portable evaluation failed: {process.returncode} {process.stderr!r}')
report_path=max(output.glob('*/evaluation.json'),key=lambda p:p.stat().st_mtime_ns)
report=core.read_json(report_path)
assert len(report['aggregate']['included'])==2
expected=dict(change_recall=.9470723090881017,change_precision=.578292456297777,road_centerline_completeness=.8552808988764045,centerline_mean_offset_px=.388288320979089,change_type_accuracy=1.)
for key,value in expected.items():assert abs(report['aggregate']['metrics'][key]-value)<1e-10,key
archive=root/f'dist/RoadResultEvaluator-v{core.VERSION}-win64.zip'
with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for file in sorted(bundle.rglob('*')):
        if file.is_file():z.write(file,file.relative_to(bundle.parent))
with zipfile.ZipFile(archive) as z:assert z.testzip() is None
proof=dict(status='passed',relocated_program=str(destination),report=str(report_path),archive=core.fingerprint(archive),
    executable=core.fingerprint(bundle/'RoadResultEvaluator.exe'),clean_python_environment=True,metrics=report['aggregate']['metrics'])
core.write_json(root/'_work/portable_validation.json',proof)
print(json.dumps(proof,ensure_ascii=False,indent=2))
