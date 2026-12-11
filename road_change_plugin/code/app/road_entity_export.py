"""SQLite road entities and reproducible report cases from temporal products."""
from __future__ import annotations

import argparse
from contextlib import closing
import csv
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile


def build_database(results, destination, reference_evidence=None, period_orders=None):
    import geopandas as gpd
    import pandas as pd

    destination = Path(destination).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(suffix='.sqlite', dir=destination.parent)
    os.close(fd)
    products = {'entities': 'life_shp', 'observations': 'observations_shp',
                'events': 'events_shp', 'event_parts': 'event_parts_shp'}
    sources = []
    try:
        with closing(sqlite3.connect(temporary)) as db, db:
            db.execute('CREATE TABLE periods(grid TEXT, period TEXT, ordinal INTEGER, PRIMARY KEY(grid,period))')
            for result in results:
                grid = str(result['grid'])
                for table, key in products.items():
                    source = Path(result.get('published', {}).get(key) or result[key]).resolve()
                    frame = gpd.read_file(source)
                    if frame.crs is None:
                        raise ValueError(f'成果缺少坐标系 {source}')
                    frame['geometry_wkt'] = frame.geometry.to_wkt()
                    data = pd.DataFrame(frame.drop(columns=frame.geometry.name))
                    if table == 'entities':
                        fields = ['road_id', 'grid_id', 'from_node', 'to_node', 'first_obs',
                                  'last_obs', 'life_state', 'present_n', 'event_n',
                                  'max_conf', 'min_conf', 'review_st', 'geometry_wkt']
                        data = data.reindex(columns=fields)
                    elif table == 'observations':
                        data = data.reindex(columns=['road_id', 'period', 'status', 'width_m', 'length_m',
                            'coverage', 'match_sc', 'extract_cf', 'geom_dev_m', 'source_fid',
                            'qa_state', 'qa_reason', 'dir_sim', 'geometry_wkt'])
                    elif table == 'events':
                        data = data.reindex(columns=['event_id', 'road_id', 'from_per', 'to_per',
                            'event_typ', 'before_st', 'after_st', 'before_w', 'after_w', 'width_diff',
                            'event_cf', 'evidence', 'qa_state', 'geometry_wkt'])
                    else:
                        data = data.reindex(columns=['event_id', 'road_id', 'from_per', 'to_per',
                            'event_typ', 'source_id', 'area_m2', 'qa_state', 'geometry_wkt'])
                    data['grid'] = grid
                    data.to_sql(table, db, if_exists='append', index=False)
                    if table == 'observations':
                        names = list(dict.fromkeys(str(p) for p in data['period']))
                        order = (period_orders or {}).get(grid) or names
                        if set(order) != set(names):
                            raise ValueError('数据库期次顺序与观测不一致')
                        db.executemany('INSERT INTO periods VALUES (?,?,?)',
                                       [(grid, name, i) for i, name in enumerate(order)])
                    digest = hashlib.sha256()
                    for suffix in ('.shp', '.dbf', '.shx', '.prj', '.cpg'):
                        part = source.with_suffix(suffix)
                        if part.exists():
                            digest.update(suffix.encode())
                            with part.open('rb') as stream:
                                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                                    digest.update(chunk)
                    sources.append(dict(grid=grid, table_name=table, path=str(source),
                                        crs=frame.crs.to_wkt(), sha256=digest.hexdigest()))
            if not sources:
                raise ValueError('当前项目尚无长时序成果')
            pd.DataFrame(sources).to_sql('sources', db, index=False)
            db.executescript('''
                CREATE UNIQUE INDEX entity_key ON entities(grid, road_id);
                CREATE UNIQUE INDEX observation_key ON observations(grid, road_id, period);
                CREATE UNIQUE INDEX event_key ON events(grid, event_id);
                CREATE INDEX event_road ON events(grid, road_id, from_per, to_per);
                CREATE INDEX part_road ON event_parts(grid, road_id);
                CREATE VIEW associations AS
                    SELECT grid, road_id, from_period, period AS to_period,
                           before_status, status AS after_status,
                           CASE WHEN before_status='present' AND status='present' THEN 'continued'
                                WHEN before_status='absent' AND status='present' THEN 'appeared'
                                WHEN before_status='present' AND status='absent' THEN 'disappeared'
                                ELSE 'state_record' END AS relation
                    FROM (SELECT o.grid,road_id,o.period,status,
                          lag(o.period) OVER (PARTITION BY o.grid,road_id ORDER BY p.ordinal) AS from_period,
                          lag(status) OVER (PARTITION BY o.grid,road_id ORDER BY p.ordinal) AS before_status
                          FROM observations o JOIN periods p ON o.grid=p.grid AND o.period=p.period)
                    WHERE from_period IS NOT NULL;
                CREATE TABLE reference_evidence (
                    grid TEXT NOT NULL, road_id TEXT NOT NULL, period TEXT NOT NULL,
                    status TEXT NOT NULL, event_type TEXT NOT NULL, to_period TEXT NOT NULL,
                    source_path TEXT NOT NULL, source_fid TEXT NOT NULL, basis TEXT NOT NULL,
                    PRIMARY KEY(grid, road_id, period));
                CREATE TABLE metadata(schema_version INTEGER, generated_utc TEXT);
                INSERT INTO metadata VALUES(1, strftime('%Y-%m-%dT%H:%M:%SZ','now'));
            ''')
            if reference_evidence:
                with Path(reference_evidence).open(encoding='utf-8-sig', newline='') as stream:
                    for row in csv.DictReader(stream):
                        key = row['grid'], row['road_id']
                        if not db.execute('SELECT 1 FROM entities WHERE grid=? AND road_id=?', key).fetchone():
                            raise ValueError(f'参考证据引用未知实体 {key}')
                        if db.execute('SELECT 1 FROM observations WHERE grid=? AND road_id=? AND period=?',
                                      (*key, row['period'])).fetchone():
                            raise ValueError('参考证据日期与已有观测重复')
                        if row['status'] not in {'present', 'absent', 'uncertain', 'no_data'}:
                            raise ValueError('参考证据状态无效')
                        if not Path(row['source_path']).is_file() or not row['basis'].strip():
                            raise ValueError('参考证据需要有效来源和判定依据')
                        columns = [c[1] for c in db.execute('PRAGMA table_info(reference_evidence)')]
                        db.execute('INSERT INTO reference_evidence VALUES (?,?,?,?,?,?,?,?,?)',
                                   [row[c] for c in columns])
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('实体数据库完整性检查失败')
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return destination


def export_case(database, destination, grid=None, road_id=None):
    destination = Path(destination)
    columns = {}
    with closing(sqlite3.connect(f'{Path(database).resolve().as_uri()}?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        if grid is None or road_id is None:
            selected = db.execute('''SELECT grid,road_id FROM entities
                ORDER BY present_n DESC, event_n DESC, grid,road_id LIMIT 1''').fetchone()
            if selected is None:
                raise ValueError('数据库没有道路实体')
            grid, road_id = selected['grid'], selected['road_id']
        entity = db.execute('SELECT * FROM entities WHERE grid=? AND road_id=?', (grid, road_id)).fetchone()
        if entity is None:
            raise ValueError(f'找不到道路实体 {grid}/{road_id}')
        records = {'entity': dict(entity)}
        for table in ('observations', 'events', 'event_parts', 'reference_evidence', 'associations'):
            order = ('period' if table in ('observations', 'reference_evidence') else
                     'from_period,to_period' if table == 'associations' else 'from_per,to_per,event_id')
            cursor = db.execute(f'SELECT * FROM {table} WHERE grid=? AND road_id=? ORDER BY {order}', (grid, road_id))
            columns[table] = [c[0] for c in cursor.description]
            records[table] = [dict(r) for r in cursor]
        records['sources'] = [dict(r) for r in db.execute('SELECT * FROM sources WHERE grid=?', (grid,))]
        records['database'] = str(Path(database).resolve())
        period_order = {r['period']: r['ordinal'] for r in db.execute('SELECT * FROM periods WHERE grid=?', (grid,))}
        records['observations'].sort(key=lambda r: period_order[r['period']])
        records['associations'].sort(key=lambda r: period_order[r['from_period']])
        records['current_status'] = records['observations'][-1]['status'] if records['observations'] else None
        timeline = []
        for row in records['observations']:
            events = [e['event_typ'] for e in records['events'] if e['to_per'] == row['period']]
            timeline.append(dict(period=row['period'], grid=grid, road_id=road_id,
                status=row['status'], width_m=row.get('width_m'),
                event_type=','.join(events), source_kind='temporal_observation'))
        for row in records['reference_evidence']:
            timeline.append(dict(period=row['period'], grid=grid, road_id=road_id,
                status=row['status'], width_m=None, event_type=row['event_type'],
                source_kind='reference_evidence'))
        records['timeline'] = sorted(timeline, key=lambda r: (period_order.get(r['period'], -1), r['period']))
    destination.mkdir(parents=True, exist_ok=True)
    (destination / 'case.json').write_text(json.dumps(records, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    for table in ('observations', 'events', 'event_parts', 'reference_evidence', 'timeline', 'associations'):
        rows = records[table]
        with (destination / f'{table}.csv').open('w', encoding='utf-8-sig', newline='') as stream:
            fields = list(rows[0]) if rows else columns[table]
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
    literal = lambda value: "'" + str(value).replace("'", "''") + "'"
    where = f'grid={literal(grid)} AND road_id={literal(road_id)}'
    sql = '\n'.join(f'SELECT * FROM {table} WHERE {where};' for table in
                    ('entities', 'observations', 'events', 'reference_evidence', 'associations'))
    (destination / 'query.sql').write_text(sql, encoding='utf-8')
    return records


def main(argv=None):
    parser = argparse.ArgumentParser(description='导出道路实体数据库及报告案例')
    parser.add_argument('--pipeline-manifest', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--grid')
    parser.add_argument('--road-id')
    parser.add_argument('--reference-evidence')
    args = parser.parse_args(argv)
    if bool(args.grid) != bool(args.road_id):
        parser.error('--grid 和 --road-id 需要同时提供')
    manifest = json.loads(Path(args.pipeline_manifest).read_text(encoding='utf-8-sig'))
    output = Path(args.output).resolve()
    orders = {str(k): v['period_order'] for k, v in manifest.get('period_orders', {}).items() if v.get('period_order')}
    results = manifest.get('temporal_results', [])
    selected = [r for r in results if args.grid is None or str(r['grid']) == args.grid]
    existing = ((selected[0].get('published') or selected[0]).get('entity_database')
                if len(selected) == 1 else None)
    database = output / 'road_entities.sqlite'
    if existing and Path(existing).is_file() and not args.reference_evidence:
        output.mkdir(parents=True, exist_ok=True)
        if Path(existing).resolve() != database.resolve():
            fd, temporary = tempfile.mkstemp(suffix='.sqlite', dir=output)
            os.close(fd)
            try:
                with closing(sqlite3.connect(f'{Path(existing).resolve().as_uri()}?mode=ro', uri=True)) as source:
                    with closing(sqlite3.connect(temporary)) as target:
                        source.backup(target)
                os.replace(temporary, database)
            finally:
                Path(temporary).unlink(missing_ok=True)
    else:
        database = build_database(selected, database, args.reference_evidence, orders)
    case = export_case(database, output / 'case', args.grid, args.road_id)
    print(json.dumps(dict(database=str(database), case=str(output / 'case'),
                          grid=case['entity']['grid'], road_id=case['entity']['road_id']), ensure_ascii=False))


if __name__ == '__main__':
    main()
