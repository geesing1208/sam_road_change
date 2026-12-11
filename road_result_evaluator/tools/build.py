from pathlib import Path
import subprocess,sys,shutil

root=Path(__file__).resolve().parents[1]
args=[sys.executable,'-m','PyInstaller','--noconfirm','--onedir','--windowed','--name','RoadResultEvaluator',
    '--distpath',str(root/'dist'),'--workpath',str(root/'build'),'--specpath',str(root/'build'),
    '--paths',str(root),'--collect-data','rasterio','--collect-data','pyogrio','--collect-data','pyproj',
    '--hidden-import','rasterio.sample','--hidden-import','rasterio.vrt','--hidden-import','rasterio._features',
    '--hidden-import','scipy.special._ufuncs_cxx','--hidden-import','shapely._geos',
    '--collect-submodules','pyogrio','--collect-submodules','rasterio','--collect-submodules','skimage.morphology']
for module in ['torch','torchvision','tensorflow','IPython','notebook','pytest','matplotlib','PyQt5','PyQt6','PySide2','fiona','osgeo','pyarrow']:
    args+=['--exclude-module',module]
args.append(str(root/'app.py'))
subprocess.run(args,cwd=root,check=True)
for name in ['README.md','METRICS_PROVENANCE.json','requirements-build.txt']:
    shutil.copy2(root/name,root/'dist/RoadResultEvaluator'/name)
