"""Render a read-only overview of archived layers at bounded display resolution."""
import base64
import io
import json
from pathlib import Path
import sys

import geopandas as gpd
import numpy as np
from PIL import Image
import pyogrio
import rasterio
from rasterio.enums import ColorInterp, Resampling
from rasterio.features import rasterize
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_bounds

from input_catalog import read_path_list

CHANGE_COLORS = {'added': '#2fe181', 'removed': '#ff5757', 'widened': '#ffbd39', 'narrowed': '#72b6ff'}


def _png(array):
    out = io.BytesIO()
    Image.fromarray(array).save(out, 'PNG')
    return base64.b64encode(out.getvalue()).decode('ascii')


def _image(source, crs, bounds, affine, size):
    values = np.zeros((3, *size), dtype='float32')
    valid = np.zeros(size, dtype=bool)
    warnings = []
    byte = True
    if not source:
        return values, valid, byte, ['缺少该期原始影像清单']
    source = Path(source)
    try:
        paths = ([entry.path for entry in read_path_list(source, require_files=False).entries]
                 if source.suffix.lower() == '.txt' else [source])
    except (OSError, ValueError) as exc:
        return values, valid, byte, [str(exc)]
    for path in paths:
        try:
            with rasterio.open(path) as dataset:
                x1, y1, x2, y2 = transform_bounds(dataset.crs, crs, *dataset.bounds)
                if x2 <= bounds[0] or y2 <= bounds[1] or x1 >= bounds[2] or y1 >= bounds[3]:
                    continue
                rgb = (ColorInterp.red, ColorInterp.green, ColorInterp.blue)
                bands = ([dataset.colorinterp.index(c) + 1 for c in rgb]
                         if all(c in dataset.colorinterp for c in rgb)
                         else [1, 2, 3] if dataset.count >= 3 else [1, 1, 1])
                byte &= all(dataset.dtypes[b - 1] == 'uint8' for b in bands)
                with WarpedVRT(dataset, crs=crs, transform=affine, height=size[0], width=size[1],
                               resampling=Resampling.bilinear,
                               add_alpha=ColorInterp.alpha not in dataset.colorinterp) as vrt:
                    pixels = vrt.read(bands, out_dtype='float32')
                    mask = (vrt.dataset_mask() > 0) & np.isfinite(pixels).all(axis=0)
                    take = mask & ~valid
                    values[:, take] = pixels[:, take]
                    valid |= mask
        except (OSError, ValueError) as exc:
            warnings.append(f'{path.name} 无法读取：{exc}')
    if not valid.any():
        warnings.append('在当前范围内没有可显示的影像像元')
    return values, valid, byte, warnings


def _overlays(layer, classified, crs, affine, size):
    if not layer:
        return {}
    frame = gpd.read_file(layer, columns=['change_typ'] if classified else []).to_crs(crs)
    colors = {**CHANGE_COLORS, 'other': '#ddb2ff'} if classified else {'all': '#ffe250'}
    groups = frame['change_typ'].where(frame['change_typ'].isin(CHANGE_COLORS), 'other') if classified else None
    result = {}
    for kind, color in colors.items():
        geometry = frame.geometry if groups is None else frame.geometry[groups == kind]
        geometry = geometry[geometry.notna() & ~geometry.is_empty]
        if geometry.empty:
            continue
        mask = rasterize(geometry, out_shape=size, transform=affine, all_touched=True)
        rgba = np.zeros((*size, 4), dtype='uint8')
        rgba[mask > 0] = (*bytes.fromhex(color[1:]), 190)
        result[kind] = _png(rgba)
    return result


def preview(request):
    extent = request.get('boundary') or request.get('layer')
    if not extent:
        raise ValueError('当前成果缺少预览范围')
    info = pyogrio.read_info(extent)
    crs = info['crs']
    left, bottom, right, top = info['total_bounds']
    dx, dy = right - left, top - bottom
    span = max(dx, dy)
    if not crs or not np.isfinite(span) or span <= 0:
        raise ValueError('成果范围或坐标系无效')
    margin = span * .025
    bounds = (left - margin, bottom - margin, right + margin, top + margin)
    size = (max(1, round(1024 * (dy + 2 * margin) / (span + 2 * margin))),
            max(1, round(1024 * (dx + 2 * margin) / (span + 2 * margin))))
    affine = from_bounds(*bounds, size[1], size[0])
    images = {period: _image(path, crs, bounds, affine, size) for period, path in request['images'].items()}
    limits = []
    for band in range(3):
        samples = [values[band, mask][::8] for values, mask, _, _ in images.values() if mask.any()]
        limits.append((0, 255) if all(byte for _, _, byte, _ in images.values()) or not samples
                      else np.percentile(np.concatenate(samples), (2, 98)))
    encoded = {}
    for period, (values, mask, _, _) in images.items():
        rgb = np.stack([np.clip((values[i] - low) * 255 / max(float(high - low), 1), 0, 255)
                        for i, (low, high) in enumerate(limits)], axis=-1).astype('uint8')
        encoded[period] = _png(np.dstack((rgb, mask.astype('uint8') * 255)))
    return dict(images=encoded, warnings={period: image[3] for period, image in images.items()},
                overlays=_overlays(request.get('layer'), request.get('classified'), crs, affine, size))


if __name__ == '__main__':
    try:
        print(json.dumps(preview(json.load(sys.stdin)), ensure_ascii=False))
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
