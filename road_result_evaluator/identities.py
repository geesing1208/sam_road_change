import hashlib
from shapely import normalize

def geometry_id(geometry, prefix='AX'):
    return prefix + hashlib.sha256(normalize(geometry).wkb).hexdigest()[:16]
