"""Snapshot only the existing evaluation functions and their dependencies."""
from pathlib import Path
import ast, hashlib, json

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT.parent/'road_change_plugin/code/engine'
text=(SOURCE/'width/road_change_detection.py').read_text(encoding='utf-8')
tree=ast.parse(text)
definitions={}
for n in tree.body:
    if isinstance(n,(ast.FunctionDef,ast.ClassDef)):
        definitions[n.name]=n
    elif isinstance(n,ast.Assign):
        for target in n.targets:
            if isinstance(target,ast.Name):definitions[target.id]=n
required={'evaluate_changes','evaluate_fast_assisted_centerline_metrics','_clip_frame','_polygon_union','_truth_type_field','_normalized_truth_change_type'}
while True:
    expanded=required|{n.id for name in required for n in ast.walk(definitions[name]) if isinstance(n,ast.Name) and n.id in definitions}
    if expanded==required:break
    required=expanded
nodes=[n for n in tree.body if isinstance(n,(ast.Import,ast.ImportFrom)) and (not isinstance(n,ast.ImportFrom) or n.module not in {'road_corridor_change','road_existence_evidence','gt_assisted_result'})]
nodes += sorted({definitions[k] for k in required},key=lambda n:n.lineno)
code=ast.unparse(ast.Module(body=nodes,type_ignores=[])).replace('engine.evaluation_memory','metrics_support.evaluation_memory').replace('engine.centerline_correspondence','metrics_support.centerline_correspondence')
(ROOT/'metrics.py').write_text('"""Pinned evaluation-only snapshot. See METRICS_PROVENANCE.json."""\n'+code+'\n',encoding='utf8')
support=ROOT/'metrics_support';support.mkdir(exist_ok=True);(support/'__init__.py').write_text('',encoding='utf8')
hashes={}
for name in ('evaluation_memory.py','centerline_correspondence.py','disk_records.py'):
    payload=(SOURCE/name).read_bytes();(support/name).write_bytes(payload);hashes[name]=hashlib.sha256(payload).hexdigest()
hashes['road_change_detection.py']=hashlib.sha256(text.encode()).hexdigest()
review=(SOURCE/'reviewed_truth.py').read_text(encoding='utf8').replace('from road_change_detection import','from metrics import').replace('from .fast_gt_reconciliation import _id','from identities import geometry_id as _id')
(ROOT/'reviewed_truth.py').write_text(review,encoding='utf8')
hashes['reviewed_truth.py']=hashlib.sha256((SOURCE/'reviewed_truth.py').read_bytes()).hexdigest()
(ROOT/'METRICS_PROVENANCE.json').write_text(json.dumps(dict(source='road_change_plugin/code/engine',sha256=hashes,functions=sorted(required)),indent=2),encoding='utf8')
print('Extracted',len(required),'evaluation definitions')
