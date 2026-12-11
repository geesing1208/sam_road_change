"""Pinned evaluation-only snapshot. See METRICS_PROVENANCE.json."""
from __future__ import annotations
import argparse
import csv
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
from affine import Affine
from rasterio.features import rasterize, shapes
from rasterio.transform import from_bounds, from_origin
from scipy.ndimage import distance_transform_edt
from shapely import STRtree, box, make_valid, union_all
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as transform_geometry
from skimage.measure import label
from skimage.morphology import skeletonize
from PIL import Image, ImageDraw, ImageFont
from metrics_support.evaluation_memory import bounded_metric, check_grid
LINE_TYPES = {'LineString', 'MultiLineString'}
POLYGON_TYPES = {'Polygon', 'MultiPolygon'}
ADDED_ALIASES = {'added', 'add', 'new', 'new_road', '新增', '新增道路', '增加道路', '新建', '新建道路', '1', '+1'}
REMOVED_ALIASES = {'removed', 'remove', 'deleted', 'delete', 'lost', 'removed_road', '消失', '灭失', '删除', '道路灭失', '废弃', '-1'}
WIDENED_ALIASES = {'widened', 'widen', 'widening', 'expanded', 'expansion', 'width_increase', '拓宽', '变宽', '加宽', '扩宽', '宽度增加'}
NARROWED_ALIASES = {'narrowed', 'narrow', 'narrowing', 'contracted', 'contraction', 'width_decrease', '变窄', '缩窄', '收窄', '宽度减少'}
WIDTH_CHANGED_ALIASES = {'width_changed', 'width_change', 'changed_width', 'width', '宽度变化', '宽度改变', '宽变', '道路宽度变化'}
CHANGE_TYPES = ('added', 'removed', 'widened', 'narrowed')
THREE_CLASS_CHANGE_TYPES = ('added', 'width_changed', 'removed')
TRUTH_TYPE_FIELDS = ('BHBM', 'bhbm', 'change_typ', 'change_type', 'change', 'type', 'class', 'label', '变化类型', '变化', '类别')
BHBM_CHANGE_TYPES = {2: 'added', 3: 'width_changed', 4: 'removed'}

def _clean_geometries(frame: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    frame = frame.loc[frame.geometry.notna()].copy()
    frame.geometry = frame.geometry.map(make_valid)
    frame = frame.loc[~frame.geometry.is_empty].copy()
    return frame.reset_index(drop=True)

def _iter_family_parts(geometry: BaseGeometry, family: str) -> Iterable[BaseGeometry]:
    if geometry.is_empty:
        return
    if family == 'line' and geometry.geom_type == 'LineString':
        yield geometry
        return
    if family == 'polygon' and geometry.geom_type == 'Polygon':
        yield geometry
        return
    if hasattr(geometry, 'geoms'):
        for part in geometry.geoms:
            yield from _iter_family_parts(part, family)

def _crs_equivalent(left, right) -> bool:
    try:
        return bool(left.equals(right))
    except (AttributeError, TypeError):
        return left == right

def _to_crs_if_needed(frame: gpd.GeoDataFrame, target_crs) -> gpd.GeoDataFrame:
    """Avoid asking PROJ to transform equivalent local engineering CRSs."""
    if _crs_equivalent(frame.crs, target_crs):
        result = frame.copy()
        return result.set_crs(target_crs, allow_override=True)
    return frame.to_crs(target_crs)

def _analysis_crs(before: gpd.GeoDataFrame, after: gpd.GeoDataFrame):
    if before.crs is None or after.crs is None:
        raise ValueError('Both road layers must define a CRS.')
    output_crs = after.crs
    before_output = _to_crs_if_needed(before, output_crs)
    after_output = after
    metric_in_metres = (output_crs.is_projected or getattr(output_crs, 'is_engineering', False)) and all((axis.unit_name and axis.unit_name.lower() in {'metre', 'meter'} for axis in output_crs.axis_info))
    if metric_in_metres:
        analysis_crs = output_crs
    else:
        nonempty_frames = [frame for frame in (before_output, after_output) if not frame.empty]
        if not nonempty_frames:
            return (before_output, after_output, output_crs, output_crs)
        bounds = np.vstack([frame.total_bounds for frame in nonempty_frames])
        (minx, miny) = np.nanmin(bounds[:, :2], axis=0)
        (maxx, maxy) = np.nanmax(bounds[:, 2:], axis=0)
        combined = gpd.GeoDataFrame(geometry=[box(minx, miny, maxx, maxy)], crs=output_crs)
        analysis_crs = combined.estimate_utm_crs()
        if analysis_crs is None:
            raise ValueError('Could not estimate a projected CRS for metric change detection.')
    return (_to_crs_if_needed(before_output, analysis_crs), _to_crs_if_needed(after_output, analysis_crs), analysis_crs, output_crs)

def _normalized_change_type(value, class_mode: str='four') -> str | None:
    if class_mode not in {'three', 'four'}:
        raise ValueError("Change evaluation class mode must be 'three' or 'four'.")
    if value is None:
        return None
    if isinstance(value, (int, float)) and (not isinstance(value, bool)):
        if not math.isfinite(float(value)) or float(value) == 0:
            return None
        return 'added' if float(value) > 0 else 'removed'
    normalized = str(value).strip().lower().replace(' ', '_')
    if normalized in ADDED_ALIASES:
        return 'added'
    if normalized in REMOVED_ALIASES:
        return 'removed'
    if normalized in WIDENED_ALIASES:
        return 'width_changed' if class_mode == 'three' else 'widened'
    if normalized in NARROWED_ALIASES:
        return 'width_changed' if class_mode == 'three' else 'narrowed'
    if normalized in WIDTH_CHANGED_ALIASES:
        return 'width_changed' if class_mode == 'three' else None
    return None

def normalized_change_series(frame: gpd.GeoDataFrame, field: str, class_mode: str) -> pd.Series:
    if field not in frame.columns:
        raise ValueError(f'Change type field does not exist: {field}')
    return frame[field].map(lambda value: _normalized_change_type(value, class_mode))

def _truth_type_field(truth: gpd.GeoDataFrame, requested: str) -> str | None:
    if requested:
        if requested not in truth.columns:
            if truth.empty:
                return None
            raise ValueError(f'Truth change type field does not exist: {requested}')
        return requested
    return next((field for field in TRUTH_TYPE_FIELDS if field in truth.columns), None)

def _normalized_truth_change_type(value, field: str | None, class_mode: str) -> str | None:
    """Normalize truth types, including the production BHBM 2/3/4 convention."""
    if field and field.casefold() == 'bhbm':
        try:
            code = int(float(str(value).strip()))
        except (TypeError, ValueError):
            return None
        mapped = BHBM_CHANGE_TYPES.get(code)
        if mapped == 'width_changed' and class_mode == 'four':
            return None
        return mapped
    return _normalized_change_type(value, class_mode)

def _polygon_union(frame: gpd.GeoDataFrame) -> BaseGeometry:
    if frame.empty:
        return box(0, 0, 0, 0)
    polygons = [geometry for geometry in frame.geometry if geometry.geom_type in POLYGON_TYPES]
    if len(polygons) != len(frame):
        raise ValueError('The validation area layer must contain only polygons.')
    return union_all(np.asarray(polygons, dtype=object))

def _clip_frame(frame: gpd.GeoDataFrame, area: BaseGeometry) -> gpd.GeoDataFrame:
    frame = _clean_evaluation_geometries(frame)
    area = _evaluation_geometry(area)
    if frame.empty:
        return frame.copy()
    clipped = frame.loc[frame.geometry.intersects(area)].copy()
    polygon_rows = clipped.geom_type.isin(POLYGON_TYPES)
    clipped.geometry = clipped.geometry.intersection(area)
    clipped.geometry = [_evaluation_geometry(geometry, polygon_only=polygon_only) for (geometry, polygon_only) in zip(clipped.geometry, polygon_rows)]
    return _clean_evaluation_geometries(clipped)

def _evaluation_geometry(geometry, *, polygon_only=False):
    """Repair polygon support without retaining collapsed rings as line truth.

    Line inputs remain supported by the existing line evaluation contract.
    Valid geometries are returned unchanged, without precision snapping.
    """
    if geometry is None or geometry.is_empty:
        return geometry
    if geometry.is_valid and geometry.geom_type in POLYGON_TYPES:
        return geometry
    polygonal = polygon_only or geometry.geom_type in POLYGON_TYPES or geometry.geom_type == 'GeometryCollection'
    cleaned = geometry if geometry.is_valid else make_valid(geometry)
    if polygonal:
        parts = list(_iter_family_parts(cleaned, 'polygon'))
        cleaned = union_all(parts)
    return cleaned

def _clean_evaluation_geometries(frame):
    frame = frame.loc[frame.geometry.notna()].copy()
    frame.geometry = frame.geometry.map(_evaluation_geometry)
    return frame.loc[~frame.geometry.is_empty & frame.geometry.is_valid].copy()

def _support_geometry(frame: gpd.GeoDataFrame, line_tolerance: float) -> BaseGeometry:
    return _support_geometries(frame.geometry, line_tolerance)

def _support_geometries(geometries, line_tolerance):
    supports = []
    for geometry in geometries:
        if geometry.geom_type in LINE_TYPES:
            if line_tolerance <= 0:
                raise ValueError('Evaluation tolerance must be greater than zero for line changes.')
            supports.append(geometry.buffer(line_tolerance))
        elif geometry.geom_type in POLYGON_TYPES:
            supports.append(geometry)
        elif hasattr(geometry, 'geoms'):
            supports.append(_support_geometries(geometry.geoms, line_tolerance))
    return union_all(np.asarray(supports, dtype=object)) if supports else box(0, 0, 0, 0)

def _metric_row(name: str, predicted: BaseGeometry, truth: BaseGeometry, validation: BaseGeometry) -> dict:
    tp = float(predicted.intersection(truth).area)
    pred_area = float(predicted.area)
    truth_area = float(truth.area)
    fp = max(0.0, pred_area - tp)
    fn = max(0.0, truth_area - tp)
    occupied = float(predicted.union(truth).area)
    validation_area = float(validation.area)
    tn = max(0.0, validation_area - occupied)
    precision = tp / (tp + fp) if tp + fp else 1.0 if truth_area == 0 else 0.0
    recall = tp / (tp + fn) if tp + fn else 1.0 if pred_area == 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    iou = tp / (tp + fp + fn) if tp + fp + fn else 1.0
    accuracy = (tp + tn) / validation_area if validation_area else 0.0
    return {'class': name, 'precision': precision, 'recall': recall, 'f1': f1, 'iou': iou, 'support_accuracy': accuracy, 'tp_m2': tp, 'fp_m2': fp, 'fn_m2': fn, 'tn_m2': tn, 'predicted_support_m2': pred_area, 'truth_support_m2': truth_area, 'validation_area_m2': validation_area, 'centerline_offset_status': 'not_applicable', 'centerline_offset_reason': '', 'centerline_avg_offset_m': None, 'truth_to_pred_avg_m': None, 'pred_to_truth_avg_m': None, 'truth_axis_length_m': 0.0, 'predicted_axis_length_m': 0.0, 'truth_distance_integral_m2': 0.0, 'predicted_distance_integral_m2': 0.0, 'included_truth_feature_count': 0, 'excluded_truth_feature_count': 0}

def _matched_object_pairs(predicted: gpd.GeoDataFrame, truth: gpd.GeoDataFrame, line_tolerance: float, iou_threshold: float) -> list[tuple[int, int]]:
    predicted_support = [_support_geometries([geometry], line_tolerance) for geometry in predicted.geometry]
    truth_support = [_support_geometries([geometry], line_tolerance) for geometry in truth.geometry]
    truth_tree = STRtree(truth_support)

    def candidates():
        for (predicted_index, predicted_geometry) in enumerate(predicted_support):
            for raw_index in truth_tree.query(predicted_geometry):
                truth_index = int(raw_index)
                truth_geometry = truth_support[truth_index]
                intersection = float(predicted_geometry.intersection(truth_geometry).area)
                if intersection <= 0:
                    continue
                union = float(predicted_geometry.union(truth_geometry).area)
                iou = intersection / union if union else 0.0
                if iou >= iou_threshold:
                    yield (iou, predicted_index, truth_index)
    from metrics_support.evaluation_memory import greedy_pairs
    return greedy_pairs(candidates())

@bounded_metric
def _centerline_offset_metrics(predicted: gpd.GeoDataFrame, truth: gpd.GeoDataFrame, evaluation_tolerance: float, object_iou_threshold: float=0.1, *, matched_pairs=None) -> dict:
    """Measure axes only for same-class object true-positive pairs."""
    total_truth_count = int(len(truth))
    result = {'centerline_offset_status': 'unavailable', 'centerline_offset_reason': '', 'centerline_avg_offset_m': None, 'truth_to_pred_avg_m': None, 'pred_to_truth_avg_m': None, 'truth_axis_length_m': 0.0, 'predicted_axis_length_m': 0.0, 'truth_distance_integral_m2': 0.0, 'predicted_distance_integral_m2': 0.0, 'included_truth_feature_count': 0, 'excluded_truth_feature_count': total_truth_count}
    if predicted.empty or truth.empty:
        result['centerline_offset_reason'] = '预测或真值中没有可配对的变化面'
        return result
    if matched_pairs is None:
        matched_pairs = _matched_object_pairs(predicted, truth, evaluation_tolerance, object_iou_threshold)
    if not matched_pairs:
        result['centerline_offset_reason'] = '同类型预测与真值中没有对象级真阳性配对'
        return result
    matched_predicted = sorted({predicted_index for (predicted_index, _truth_index) in matched_pairs})
    matched_truth = sorted({truth_index for (_predicted_index, truth_index) in matched_pairs})
    predicted = predicted.iloc[matched_predicted].reset_index(drop=True)
    truth = truth.iloc[matched_truth].reset_index(drop=True)
    predicted_supports = [_support_geometry(predicted.iloc[[index]], evaluation_tolerance) for index in range(len(predicted))]
    truth_supports = [_support_geometry(truth.iloc[[index]], evaluation_tolerance) for index in range(len(truth))]
    truth_match_supports = [geometry.buffer(evaluation_tolerance) for geometry in truth_supports]
    from metrics_support.evaluation_memory import intersection_groups
    groups = intersection_groups(predicted_supports, truth_match_supports)
    if not groups:
        result['centerline_offset_reason'] = '没有空间对应的预测与真值变化对象'
        return result
    truth_length = predicted_length = truth_integral = predicted_integral = 0.0
    included_truth: set[int] = set()
    close_distance = max(0.5, float(evaluation_tolerance))
    for (predicted_indices, truth_indices) in groups:
        predicted_geometry = union_all(np.asarray([predicted_supports[index] for index in predicted_indices], dtype=object))
        truth_geometry = union_all(np.asarray([truth_supports[index] for index in truth_indices], dtype=object))
        if len(predicted_indices) > 1 or len(truth_indices) > 1:
            predicted_closed = predicted_geometry.buffer(close_distance).buffer(-close_distance)
            truth_closed = truth_geometry.buffer(close_distance).buffer(-close_distance)
            if not predicted_closed.is_empty:
                predicted_geometry = predicted_closed
            if not truth_closed.is_empty:
                truth_geometry = truth_closed
        minx = min(predicted_geometry.bounds[0], truth_geometry.bounds[0])
        miny = min(predicted_geometry.bounds[1], truth_geometry.bounds[1])
        maxx = max(predicted_geometry.bounds[2], truth_geometry.bounds[2])
        maxy = max(predicted_geometry.bounds[3], truth_geometry.bounds[3])
        resolution = max(0.25, min(2.0, float(evaluation_tolerance) / 4.0))
        width = max(1, int(math.ceil((maxx - minx) / resolution)) + 4)
        height = max(1, int(math.ceil((maxy - miny) / resolution)) + 4)
        max_pixels = 8000000
        if width * height > max_pixels:
            scale = math.sqrt(width * height / max_pixels)
            resolution *= scale
            width = max(1, int(math.ceil((maxx - minx) / resolution)) + 4)
            height = max(1, int(math.ceil((maxy - miny) / resolution)) + 4)
        check_grid((height, width))
        transform = from_origin(minx - 2 * resolution, maxy + 2 * resolution, resolution, resolution)

        def axis(geometry: BaseGeometry) -> np.ndarray:
            mask = rasterize([(geometry, 1)], out_shape=(height, width), transform=transform, fill=0, dtype='uint8', all_touched=True).astype(bool)
            return skeletonize(mask)
        predicted_axis = axis(predicted_geometry)
        truth_axis = axis(truth_geometry)
        predicted_count = int(predicted_axis.sum())
        truth_count = int(truth_axis.sum())
        if predicted_count == 0 or truth_count == 0:
            continue
        distance_to_predicted = distance_transform_edt(~predicted_axis, sampling=(resolution, resolution))
        distance_to_truth = distance_transform_edt(~truth_axis, sampling=(resolution, resolution))
        group_truth_length = float(truth_count * resolution)
        group_predicted_length = float(predicted_count * resolution)
        truth_integral += float(distance_to_predicted[truth_axis].mean()) * group_truth_length
        predicted_integral += float(distance_to_truth[predicted_axis].mean()) * group_predicted_length
        truth_length += group_truth_length
        predicted_length += group_predicted_length
        included_truth.update(truth_indices)
    if truth_length <= 0 or predicted_length <= 0:
        result['centerline_offset_reason'] = '已匹配变化面无法提取稳定中心轴'
        return result
    truth_to_predicted = truth_integral / truth_length
    predicted_to_truth = predicted_integral / predicted_length
    result.update({'centerline_offset_status': 'computed', 'centerline_offset_reason': '仅统计同类型对象级真阳性配对；双线道路先合并为走廊，再计算双向长度加权骨架偏移', 'centerline_avg_offset_m': (truth_integral + predicted_integral) / (truth_length + predicted_length), 'truth_to_pred_avg_m': truth_to_predicted, 'pred_to_truth_avg_m': predicted_to_truth, 'truth_axis_length_m': truth_length, 'predicted_axis_length_m': predicted_length, 'truth_distance_integral_m2': truth_integral, 'predicted_distance_integral_m2': predicted_integral, 'included_truth_feature_count': len(included_truth), 'excluded_truth_feature_count': int(total_truth_count - len(included_truth))})
    return result

def _object_metric_values(predicted: gpd.GeoDataFrame, truth: gpd.GeoDataFrame, line_tolerance: float, iou_threshold: float, *, matched_pairs=None) -> dict:
    if matched_pairs is None:
        matched_pairs = _matched_object_pairs(predicted, truth, line_tolerance, iou_threshold)
    matched_predicted = {predicted_index for (predicted_index, _truth_index) in matched_pairs}
    matched_truth = {truth_index for (_predicted_index, truth_index) in matched_pairs}
    true_positive = len(matched_predicted)
    false_positive = len(predicted) - true_positive
    false_negative = len(truth) - len(matched_truth)
    precision = true_positive / len(predicted) if len(predicted) else 1.0 if not len(truth) else 0.0
    recall = true_positive / len(truth) if len(truth) else 1.0 if not len(predicted) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {'object_precision': precision, 'object_recall': recall, 'object_f1': f1, 'object_tp': true_positive, 'object_fp': false_positive, 'object_fn': false_negative}

def _expand_by_pixels(geometry, metric_crs, position_grid, tolerance):
    """Expand in the actual affine image grid, then return metric geometry."""
    from shapely.affinity import affine_transform
    (image_crs, image_transform) = position_grid
    transform = Affine(*tuple(image_transform)[:6])
    inverse = ~transform
    tolerance = float(tolerance)
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError('Position tolerance must be a finite nonnegative pixel distance')
    if geometry.is_empty:
        return geometry
    image_geometry = gpd.GeoSeries([geometry], crs=metric_crs).to_crs(image_crs).iloc[0]
    pixels = affine_transform(image_geometry, [inverse.a, inverse.b, inverse.d, inverse.e, inverse.c, inverse.f])
    expanded_pixels = pixels.buffer(tolerance) if tolerance else pixels
    world = affine_transform(expanded_pixels, [transform.a, transform.b, transform.d, transform.e, transform.c, transform.f])
    return make_valid(gpd.GeoSeries([world], crs=image_crs).to_crs(metric_crs).iloc[0])

def evaluate_changes(predicted: gpd.GeoDataFrame, truth: gpd.GeoDataFrame, validation_area: gpd.GeoDataFrame | None=None, truth_type_field: str='', evaluation_tolerance: float=5.0, class_mode: str='four', object_iou_threshold: float=0.1, *, truth_extent: gpd.GeoDataFrame | None=None, position_grid: tuple | None=None, position_tolerance_px: float=4.0) -> tuple[list[dict], dict]:
    evaluation_started = time.perf_counter()
    if predicted.crs is None or truth.crs is None:
        raise ValueError('Predicted changes and truth must define a CRS.')
    predicted = _clean_evaluation_geometries(predicted)
    truth = _clean_evaluation_geometries(truth)
    if truth_extent is None:
        (predicted, truth, metric_crs, _output_crs) = _analysis_crs(predicted, truth)
    else:
        (predicted, truth_extent, metric_crs, _output_crs) = _analysis_crs(predicted, _clean_evaluation_geometries(truth_extent))
        truth = _to_crs_if_needed(truth, metric_crs)
    predicted = _clean_evaluation_geometries(predicted)
    truth = _clean_evaluation_geometries(truth)
    field = _truth_type_field(truth, truth_type_field)
    truth = truth.copy()
    if class_mode not in {'three', 'four'}:
        raise ValueError("Change evaluation class mode must be 'three' or 'four'.")
    if not 0 < object_iou_threshold <= 1:
        raise ValueError('Object IoU threshold must be greater than zero and at most one.')
    predicted = predicted.copy()
    predicted['_eval_type'] = normalized_change_series(predicted, 'change_typ', class_mode)
    truth['_eval_type'] = truth[field].map(lambda value: _normalized_truth_change_type(value, field, class_mode)) if field else None
    if validation_area is not None:
        if validation_area.crs is None:
            raise ValueError('The validation area layer must define a CRS.')
        validation = _polygon_union(_clean_evaluation_geometries(_clean_evaluation_geometries(validation_area).to_crs(predicted.crs)))
        validation_extent_source = 'validation_area'
    else:
        extent_truth = truth if truth_extent is None else truth_extent
        extent_source = extent_truth if not extent_truth.empty else predicted
        if extent_source.empty:
            validation = box(0.0, 0.0, 1.0, 1.0)
            validation_extent_source = 'empty_default'
        else:
            (minx, miny, maxx, maxy) = extent_source.total_bounds
            pad = max(evaluation_tolerance * 4.0, max(maxx - minx, maxy - miny) * 0.02, 1.0)
            validation = box(minx - pad, miny - pad, maxx + pad, maxy + pad)
            validation_extent_source = 'truth_bounds' if not extent_truth.empty else 'prediction_bounds'
    predicted = _clip_frame(predicted, validation)
    truth = _clip_frame(truth, validation)
    clipping_seconds = time.perf_counter() - evaluation_started
    matching_seconds = 0.0

    def match_objects(left, right):
        nonlocal matching_seconds
        started = time.perf_counter()
        pairs = _matched_object_pairs(left, right, evaluation_tolerance, object_iou_threshold)
        matching_seconds += time.perf_counter() - started
        return pairs

    def area_row(name, predicted_support, truth_support, domain):
        result = _metric_row(name, predicted_support, truth_support, domain)
        if position_grid is None:
            return result
        tolerance = float(position_tolerance_px)
        covered = min(result['truth_support_m2'], float(truth_support.intersection(_expand_by_pixels(predicted_support, metric_crs, position_grid, tolerance)).area))
        supported = min(result['predicted_support_m2'], float(predicted_support.intersection(_expand_by_pixels(truth_support, metric_crs, position_grid, tolerance)).area))
        result.update(change_metric_method='area_with_pixel_tolerance_v1', change_match_tolerance_px=tolerance, position_covered_truth_m2=covered, position_supported_prediction_m2=supported, change_recall=covered / result['truth_support_m2'] if result['truth_support_m2'] else float(not result['predicted_support_m2']), change_precision=supported / result['predicted_support_m2'] if result['predicted_support_m2'] else float(not result['truth_support_m2']))
        return result
    overall = area_row('all', _support_geometry(predicted, evaluation_tolerance).intersection(validation), _support_geometry(truth, evaluation_tolerance).intersection(validation), validation)
    overall.update(_object_metric_values(predicted, truth, evaluation_tolerance, object_iou_threshold, matched_pairs=match_objects(predicted, truth)))
    rows = [overall]
    classified = int(truth['_eval_type'].notna().sum()) if field else 0
    if field:
        evaluation_types = THREE_CLASS_CHANGE_TYPES if class_mode == 'three' else CHANGE_TYPES
        for change_type in evaluation_types:
            pred_part = predicted.loc[predicted['_eval_type'] == change_type]
            truth_part = truth.loc[truth['_eval_type'] == change_type]
            row = area_row(change_type, _support_geometry(pred_part, evaluation_tolerance).intersection(validation), _support_geometry(truth_part, evaluation_tolerance).intersection(validation), validation)
            pairs = match_objects(pred_part, truth_part)
            row.update(_object_metric_values(pred_part, truth_part, evaluation_tolerance, object_iou_threshold, matched_pairs=pairs))
            if change_type in {'added', 'removed'}:
                row.update(_centerline_offset_metrics(pred_part, truth_part, evaluation_tolerance, object_iou_threshold, matched_pairs=pairs))
            elif change_type == 'width_changed':
                row.update({'centerline_offset_status': 'excluded', 'centerline_offset_reason': '宽度变化真值面不唯一确定道路中心线，未计算中心线偏移', 'excluded_truth_feature_count': int(len(truth_part))})
            rows.append(row)
        offset_rows = [row for row in rows if row['class'] in {'added', 'removed'}]
        truth_length = sum((float(row['truth_axis_length_m']) for row in offset_rows))
        predicted_length = sum((float(row['predicted_axis_length_m']) for row in offset_rows))
        truth_integral = sum((float(row['truth_distance_integral_m2']) for row in offset_rows))
        predicted_integral = sum((float(row['predicted_distance_integral_m2']) for row in offset_rows))
        included_count = sum((int(row['included_truth_feature_count']) for row in offset_rows))
        unmatched_eligible_count = sum((int(row['excluded_truth_feature_count']) for row in offset_rows))
        if truth_length > 0.0 and predicted_length > 0.0:
            overall.update({'centerline_offset_status': 'computed', 'centerline_offset_reason': '新增和灭失分别按对象级真阳性配对后汇总；宽度变化及对象级假阳性/假阴性已排除', 'centerline_avg_offset_m': (truth_integral + predicted_integral) / (truth_length + predicted_length), 'truth_to_pred_avg_m': truth_integral / truth_length, 'pred_to_truth_avg_m': predicted_integral / predicted_length, 'truth_axis_length_m': truth_length, 'predicted_axis_length_m': predicted_length, 'truth_distance_integral_m2': truth_integral, 'predicted_distance_integral_m2': predicted_integral, 'included_truth_feature_count': included_count, 'excluded_truth_feature_count': unmatched_eligible_count})
        else:
            overall.update({'centerline_offset_status': 'unavailable', 'centerline_offset_reason': '新增或灭失类别中没有可双向配对的中心轴', 'truth_axis_length_m': truth_length, 'predicted_axis_length_m': predicted_length, 'truth_distance_integral_m2': truth_integral, 'predicted_distance_integral_m2': predicted_integral, 'included_truth_feature_count': included_count, 'excluded_truth_feature_count': unmatched_eligible_count})
        width_truth_count = int((truth['_eval_type'] == 'width_changed').sum())
        overall['excluded_truth_feature_count'] = width_truth_count + unmatched_eligible_count
        detected_truth = _support_geometry(predicted, evaluation_tolerance).intersection(_support_geometry(truth, evaluation_tolerance)).intersection(validation)
        correctly_classified_parts = []
        for change_type in evaluation_types:
            pred_part = predicted.loc[predicted['_eval_type'] == change_type]
            truth_part = truth.loc[truth['_eval_type'] == change_type]
            correctly_classified_parts.append(_support_geometry(pred_part, evaluation_tolerance).intersection(_support_geometry(truth_part, evaluation_tolerance)).intersection(validation))
        correctly_classified = union_all(np.asarray(correctly_classified_parts, dtype=object))
        overall['change_area_recall'] = overall['recall']
        overall['type_judgment_accuracy'] = float(correctly_classified.area) / float(detected_truth.area) if float(detected_truth.area) > 0 else 0.0
        overall['correctly_classified_m2'] = float(correctly_classified.area)
        overall['detected_truth_m2'] = float(detected_truth.area)
    metadata = {'truth_type_field': field, 'classified_truth_features': classified, 'total_truth_features': len(truth), 'validation_extent_source': validation_extent_source, 'evaluation_tolerance_m': evaluation_tolerance, 'class_mode': class_mode, 'evaluation_classes': list(THREE_CLASS_CHANGE_TYPES if class_mode == 'three' else CHANGE_TYPES), 'object_iou_threshold': object_iou_threshold, 'metric_definition': 'Area support metrics; line features are buffered by the evaluation tolerance.', 'metric_crs': str(metric_crs), 'centerline_offset_definition': '仅对空间匹配的新增和灭失变化对象计算骨架双向长度加权平均距离；同一真值道路面对应双线预测时先合并成道路走廊；漏检由查全率评价，不混入位置偏移；BHBM=3 宽度变化面无法唯一确定道路中心线，因此排除。', 'headline_metric_definition': {'change_area_recall': 'Area of truth changes covered by any predicted change / total truth change area.', 'type_judgment_accuracy': 'Correctly classified detected truth area / truth change area covered by any prediction.'}}
    if position_grid is not None:
        metadata['change_metric_method'] = 'area_with_pixel_tolerance_v1'
        metadata['change_match_tolerance_px'] = float(position_tolerance_px)
        metadata['headline_metric_definition'].update(change_recall='Truth area within the pixel tolerance of any prediction / unchanged truth area.', change_precision='Prediction area within the pixel tolerance of any truth / unchanged prediction area.')
    metadata['evaluation_clipping_seconds'] = clipping_seconds
    metadata['evaluation_matching_seconds'] = matching_seconds
    metadata['evaluation_total_seconds'] = time.perf_counter() - evaluation_started
    print(f"[Fast timing] evaluation_clipping={clipping_seconds:.6f}s evaluation_matching={metadata['evaluation_matching_seconds']:.6f}s evaluation_total={metadata['evaluation_total_seconds']:.6f}s", flush=True)
    return (rows, metadata)

@bounded_metric
def evaluate_fast_assisted_centerline_metrics(predicted: gpd.GeoDataFrame, truth: gpd.GeoDataFrame, *, truth_type_field: str='', image_crs, image_transform, image_shape: tuple[int, int], validation_area: gpd.GeoDataFrame | None=None, centerline_match_tolerance_px: float=4.0) -> dict:
    """Measure Final added/removed axes directly on the source image grid."""
    if image_crs is None:
        raise ValueError('Fast assisted evaluation image CRS is required.')
    transform = Affine(*tuple(image_transform)[:6])
    (height, width) = (int(image_shape[0]), int(image_shape[1]))
    if height <= 0 or width <= 0:
        raise ValueError('Fast assisted evaluation image shape must be positive.')
    predicted = _clean_geometries(predicted)
    truth = _clean_geometries(truth)
    if predicted.crs is None or truth.crs is None:
        raise ValueError('Fast assisted prediction and truth must define a CRS.')
    predicted = predicted.to_crs(image_crs)
    truth = truth.to_crs(image_crs)
    validation = None
    if validation_area is not None and (not validation_area.empty):
        validation = _polygon_union(_clean_geometries(validation_area).to_crs(image_crs))
        truth = _clip_frame(truth, validation)
        predicted = _clip_frame(predicted, validation)
    field = _truth_type_field(truth, truth_type_field)
    truth = truth.copy()
    truth['_fast_type'] = truth[field].map(lambda value: _normalized_truth_change_type(value, field, 'three')) if field else None
    predicted = predicted.copy()
    predicted['_fast_type'] = normalized_change_series(predicted, 'change_typ', 'three')
    eligible = {'added', 'removed'}
    truth = truth.loc[truth['_fast_type'].isin(eligible)].copy()
    predicted = predicted.loc[predicted['_fast_type'].isin(eligible)].copy()
    inverse = ~transform

    def to_pixel_geometry(geometry):

        def coordinates(x, y, z=None):
            columns = inverse.a * np.asarray(x) + inverse.b * np.asarray(y) + inverse.c
            rows = inverse.d * np.asarray(x) + inverse.e * np.asarray(y) + inverse.f
            if z is None:
                return (columns, rows)
            return (columns, rows, z)
        return make_valid(transform_geometry(coordinates, geometry))
    image_extent = box(0.0, 0.0, float(width), float(height))
    truth.geometry = truth.geometry.map(lambda geometry: make_valid(to_pixel_geometry(geometry).intersection(image_extent)))
    predicted.geometry = predicted.geometry.map(lambda geometry: make_valid(to_pixel_geometry(geometry).intersection(image_extent)))

    def components(frame):
        records = [dict(_fast_type=row._fast_type, geometry=part) for (_, row) in frame.iterrows() for family in ('polygon', 'line') for part in _iter_family_parts(row.geometry, family)]
        return gpd.GeoDataFrame(records, columns=['_fast_type', 'geometry'], geometry='geometry', crs=frame.crs)
    truth = components(truth)
    predicted = components(predicted)
    from metrics_support.centerline_correspondence import axis_samples, corresponding_distances, METHOD, SEARCH_PX
    tolerance = float(centerline_match_tolerance_px)
    search_radius = max(32.0, 8.0 * tolerance)

    def raster_axes(primary_geometry, reference_geometries):
        reference_geometry = union_all(np.asarray(reference_geometries, dtype=object)) if reference_geometries else None
        bounds_geometry = primary_geometry.union(reference_geometry) if reference_geometry is not None and (not reference_geometry.is_empty) else primary_geometry
        (min_x, min_y, max_x, max_y) = bounds_geometry.bounds
        padding = int(math.ceil(max(2.0, tolerance + 2.0)))
        column_start = max(0, int(math.floor(min_x)) - padding)
        row_start = max(0, int(math.floor(min_y)) - padding)
        column_stop = min(width, int(math.ceil(max_x)) + padding + 1)
        row_stop = min(height, int(math.ceil(max_y)) + padding + 1)
        local_shape = (row_stop - row_start, column_stop - column_start)
        check_grid(local_shape)
        if local_shape[0] <= 0 or local_shape[1] <= 0:
            empty = np.zeros((0, 0), dtype=bool)
            return (empty, empty, (column_start, row_start))
        local_transform = Affine.translation(column_start, row_start)
        primary_mask = rasterize([(primary_geometry, 1)], out_shape=local_shape, transform=local_transform, fill=0, dtype='uint8', all_touched=True).astype(bool)
        reference_mask = rasterize([(reference_geometry, 1)], out_shape=local_shape, transform=local_transform, fill=0, dtype='uint8', all_touched=True).astype(bool) if reference_geometry is not None and (not reference_geometry.is_empty) else np.zeros(local_shape, dtype=bool)
        return (skeletonize(primary_mask), skeletonize(reference_mask), (column_start, row_start))
    truth_length_px = covered_truth_length_px = 0.0
    predicted_length_px = offset_integral_px2 = 0.0
    all_predicted_length_px = 0.0
    for change_type in ('added', 'removed'):
        truth_part = truth.loc[truth['_fast_type'] == change_type].copy()
        predicted_part = predicted.loc[predicted['_fast_type'] == change_type].copy()
        predicted_index = predicted_part.sindex if not predicted_part.empty else None
        for truth_geometry in truth_part.geometry:
            candidate_geometries = []
            if predicted_index is not None:
                positions = np.asarray(predicted_index.query(truth_geometry.buffer(search_radius), predicate='intersects'), dtype=int).reshape(-1)
                candidate_geometries = predicted_part.iloc[positions.tolist()].geometry.tolist()
            (truth_axis, predicted_axis, _) = raster_axes(truth_geometry, candidate_geometries)
            truth_count = int(truth_axis.sum())
            if truth_count == 0:
                continue
            truth_length_px += float(truth_count)
            if predicted_axis.any():
                distance_to_predicted = distance_transform_edt(~predicted_axis)
                covered_truth_length_px += float(np.count_nonzero(distance_to_predicted[truth_axis] <= tolerance))

        def samples(frame):
            parts = []
            for geometry in frame.geometry:
                (axis, _, origin) = raster_axes(geometry, [])
                parts.append(axis_samples(axis, origin))
            return np.concatenate(parts) if parts else np.empty((0, 5))
        (predicted_samples, truth_samples) = (samples(predicted_part), samples(truth_part))
        (distances, weights) = corresponding_distances(predicted_samples, truth_samples)
        all_predicted_length_px += float(predicted_samples[:, 4].sum())
        predicted_length_px += float(weights.sum())
        offset_integral_px2 += float(distances @ weights)
    return {'road_centerline_completeness': covered_truth_length_px / truth_length_px if truth_length_px > 0 else None, 'centerline_mean_offset_px': offset_integral_px2 / predicted_length_px if predicted_length_px > 0 else None, 'centerline_offset_status': 'computed' if predicted_length_px > 0 else 'unavailable', 'centerline_offset_reason': '原始影像像素坐标；同类道路双向对应段按弧长加权；超出4px的已匹配距离仍计入' if predicted_length_px > 0 else '没有可比较的预测与真值骨架，未使用米制结果替代', 'centerline_offset_method': METHOD, 'centerline_association_radius_px': SEARCH_PX, 'centerline_total_prediction_length_px': all_predicted_length_px, 'centerline_unmatched_prediction_length_px': max(0.0, all_predicted_length_px - predicted_length_px), 'centerline_matched_prediction_fraction': predicted_length_px / all_predicted_length_px if all_predicted_length_px else None, 'centerline_match_tolerance_px': tolerance, 'truth_centerline_length_px': float(truth_length_px), 'covered_truth_centerline_length_px': float(covered_truth_length_px), 'predicted_centerline_length_px': float(predicted_length_px), 'centerline_offset_integral_px2': float(offset_integral_px2), 'centerline_offset_unit': 'px'}
