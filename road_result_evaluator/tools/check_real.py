from pathlib import Path
import sys,json,hashlib,copy
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
import core

source=Path(sys.argv[1]).resolve();output=Path(sys.argv[2]).resolve()
project=core.load_project(source)
for i,row in enumerate(project['rows']):row['enabled']=i<2
paths={Path(project['manifest_path']),source/'project_config.json'}
for row in project['rows'][:2]:
    for name in ('predicted','truth','area'):
        paths.update(core.dataset_files(row[name]))
    for name in ('record','original'):
        value=row['review'].get(name)
        if value and Path(value).is_file():paths.update(core.dataset_files(value))
before={str(p):(p.stat().st_mtime_ns,core.fingerprint(p)['sha256']) for p in paths}
folder,report=core.run_evaluation(project,output,print)
expected=dict(change_recall=.9470723090881017,change_precision=.578292456297777,road_centerline_completeness=.8552808988764045,centerline_mean_offset_px=.388288320979089,change_type_accuracy=1.)
for key,value in expected.items():assert abs(report['aggregate']['metrics'][key]-value)<1e-10,(key,report['aggregate']['metrics'][key])
copies,count=core.copy_results(project,output,progress=print)
assert all((Path(p).stat().st_mtime_ns,core.fingerprint(p)['sha256'])==v for p,v in before.items())
core.write_json(output/'real_validation.json',dict(status='passed',evaluation=folder,copies=copies,copied_files=count,unchanged_source_files=len(before),metrics=report['aggregate']['metrics']))
print('REAL VALIDATION PASSED')
