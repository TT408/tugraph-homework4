"""Audit official CSV joins and export a provenance-preserving graph. No DB writes."""
import csv
import hashlib
import html
import json
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'data/raw'


def save(path, obj):
    target = ROOT / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')


def main():
    tables = {}
    audit = {}
    hashes = {}
    for path in sorted(RAW.glob('*.csv')):
        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        with path.open(encoding='utf-8-sig', newline='') as stream:
            reader = csv.DictReader(stream)
            rows = list(reader)
        if any(None in row or any(v is None for v in row.values()) for row in rows):
            raise ValueError(f'Inconsistent CSV width: {path.name}')
        tables[path.name] = [
            {key: html.unescape(value).strip() for key, value in row.items()}
            for row in rows if any(value.strip() for value in row.values())
        ]
        audit[path.name] = {
            'records': len(rows), 'columns': reader.fieldnames,
            'empty_records_removed': sum(not any(value.strip() for value in row.values()) for row in rows),
            'duplicates': len(rows) - len({tuple(row.items()) for row in rows}),
            'missing_or_unavailable': {key: sum(row[key].strip() in ('', '-', 'N/A') for row in rows)
                                       for key in reader.fieldnames},
            'sha256': hashes[path.name],
        }
    nodes = {}
    edges = {}
    rejected = []

    def evidence(file, row):
        return {'file': file, 'csv_record': row, 'sha256': hashes[file]}

    def node(label, key, props, source):
        identity = (label, key)
        if identity not in nodes:
            nodes[identity] = dict(label=label, id=key, properties=props, evidence=[])
        elif nodes[identity]['properties'] != props:
            old = nodes[identity]['properties']
            if label == 'BusStop' and all(old[k] == props[k] for k in ('STATION_LATITUDE', 'STATION_LONGITUDE')):
                for alias in props['aliases']:
                    if alias not in old['aliases']:
                        old['aliases'].append(alias)
            else:
                raise ValueError(f'Conflicting node attributes: {identity}')
        if source not in nodes[identity]['evidence']:
            nodes[identity]['evidence'].append(source)

    def edge(kind, source, target, props, proof):
        if source not in nodes or target not in nodes:
            rejected.append(dict(reason='missing_endpoint', type=kind, source=source, target=target, evidence=proof))
            return
        key = (kind, source, target, json.dumps(props, sort_keys=True, ensure_ascii=False))
        if key not in edges:
            edges[key] = dict(type=kind, source={'label': source[0], 'id': source[1]},
                              target={'label': target[0], 'id': target[1]}, properties=props, evidence=[])
        if proof not in edges[key]['evidence']:
            edges[key]['evidence'].append(proof)

    for file, system, code_key, id_key in (
        ('mtr_lines_and_stations.csv', 'MTR', 'Station Code', 'Station ID'),
        ('light_rail_routes_and_stops.csv', 'LR', 'Stop Code', 'Stop ID'),
    ):
        groups = defaultdict(list)
        for number, row in enumerate(tables[file], 1):
            proof = evidence(file, number)
            sid = system + ':' + row[id_key]
            lid = system + ':' + row['Line Code']
            node('Station', sid, dict(system=system, code=row[code_key], name_zh=row['Chinese Name'], name_en=row['English Name']), proof)
            node('Line', lid, dict(system=system, code=row['Line Code']), proof)
            edge('CONTAINS', ('Line', lid), ('Station', sid), {}, proof)
            groups[(lid, row['Direction'])].append((Decimal(row['Sequence']), sid, proof))
        for (lid, direction), stops in groups.items():
            stops.sort(key=lambda x: x[0])
            if len({x[0] for x in stops}) != len(stops):
                raise ValueError(f'Duplicate sequence: {lid}/{direction}')
            for previous, current in zip(stops, stops[1:]):
                if previous[1] == current[1]:
                    rejected.append(dict(reason='consecutive_identical_rail_stop', evidence=current[2]))
                    continue
                edge('NEXT_TO', ('Station', previous[1]), ('Station', current[1]),
                     dict(line_id=lid, direction=direction), previous[2])
                edge('NEXT_TO', ('Station', previous[1]), ('Station', current[1]),
                     dict(line_id=lid, direction=direction), current[2])

    fare_specs = [
        ('mtr_lines_fares.csv', 'MTR', 'SRC_STATION_ID', 'DEST_STATION_ID'),
        ('airport_express_fares.csv', 'MTR', 'ST_FROM_ID', 'ST_TO_ID'),
        ('light_rail_fares.csv', 'LR', 'from_station_id', 'to_station_id'),
    ]
    for file, system, from_key, to_key in fare_specs:
        pairs = set()
        for number, row in enumerate(tables[file], 1):
            pair = (row[from_key], row[to_key])
            if pair in pairs:
                raise ValueError(f'Duplicate fare OD: {file}/{pair}')
            pairs.add(pair)
            source, target = ('Station', system + ':' + pair[0]), ('Station', system + ':' + pair[1])
            proof = evidence(file, number)
            if source not in nodes or target not in nodes:
                rejected.append(dict(reason='fare_id_unresolved', source=source, target=target, evidence=proof, raw=row))
                continue
            amounts = {}
            for key, value in row.items():
                if 'fare' in key.lower():
                    if value in ('', '-', 'N/A'):
                        amounts[key] = None
                    else:
                        try:
                            amount = Decimal(value)
                        except InvalidOperation as exc:
                            raise ValueError(f'Invalid amount {file}/{number}/{key}') from exc
                        if not amount.is_finite() or amount < 0:
                            raise ValueError('Fare must be finite and nonnegative')
                        amounts[key] = str(amount)
            fid = file.removesuffix('.csv') + ':' + ':'.join(pair)
            node('Fare', fid, dict(currency='HKD', amounts=amounts, source_table=file), proof)
            edge('HAS_FARE', source, ('Fare', fid), {}, proof)
            edge('TO_STATION', ('Fare', fid), target, {}, proof)

    file = 'barrier_free_facility_category.csv'
    for number, row in enumerate(tables[file], 1):
        proof = evidence(file, number)
        node('FacilityCategory', row['Category_Id'], dict(name_zh=row['Category_Zh'], name_en=row['Category_En']), proof)
        node('Facility', row['Item_Code'], dict(name_zh=row['Facility_Zh'], name_en=row['Facility_En']), proof)
        edge('BELONGS_TO', ('Facility', row['Item_Code']), ('FacilityCategory', row['Category_Id']), {}, proof)
    file = 'barrier_free_facilities.csv'
    for number, row in enumerate(tables[file], 1):
        proof = evidence(file, number)
        if row['Value'] == 'Y':
            edge('HAS_FACILITY', ('Station', 'MTR:' + row['Station_No']), ('Facility', row['Key']),
                 dict(location_zh=row['AJTextZh'], location_en=row['AJTextEn'], availability='static_provision_only'), proof)
        elif row['Value'] != 'N':
            rejected.append(dict(reason='unknown_facility_value', raw=row, evidence=proof))

    file = 'mtr_bus_routes.csv'
    for number, row in enumerate(tables[file], 1):
        key = 'BUS:' + row['REFERENCE_ID']
        if ('BusRoute', key) in nodes:
            raise ValueError('Duplicate bus REFERENCE_ID')
        node('BusRoute', key, row, evidence(file, number))
    file = 'mtr_bus_stops.csv'
    bus_groups = defaultdict(list)
    for number, row in enumerate(tables[file], 1):
        proof = evidence(file, number)
        sid = 'BUS:' + row['STATION_ID']
        props = {key: row[key] for key in ('STATION_NAME_CHI', 'STATION_NAME_ENG', 'STATION_LATITUDE', 'STATION_LONGITUDE')}
        props['aliases'] = [row['STATION_NAME_CHI'], row['STATION_NAME_ENG']]
        node('BusStop', sid, props, proof)
        rid = 'BUS:' + row['REFERENCE_ID']
        edge('SERVES', ('BusRoute', rid), ('BusStop', sid),
             dict(direction=row['DIRECTION'], sequence=int(row['STATION_SEQNO'])), proof)
        bus_groups[(rid, row['DIRECTION'])].append((int(row['STATION_SEQNO']), sid, proof))
    for (rid, direction), stops in bus_groups.items():
        stops.sort()
        if len({x[0] for x in stops}) != len(stops):
            raise ValueError(f'Duplicate bus sequence: {rid}/{direction}')
        for previous, current in zip(stops, stops[1:]):
            edge('BUS_NEXT_TO', ('BusStop', previous[1]), ('BusStop', current[1]),
                 dict(route_id=rid, direction=direction), current[2])
    file = 'mtr_bus_fares.csv'
    for number, row in enumerate(tables[file], 1):
        proof = evidence(file, number)
        fid = 'BUS:' + row['REFERENCE_ID']
        if ('BusRoute', fid) not in nodes:
            rejected.append(dict(reason='bus_fare_route_unresolved', raw=row, evidence=proof))
            continue
        node('BusFare', fid, row, proof)
        edge('HAS_BUS_FARE', ('BusRoute', fid), ('BusFare', fid), {}, proof)

    save('data/processed/nodes.json', list(nodes.values()))
    save('data/processed/edges.json', list(edges.values()))
    save('data/processed/quarantine.json', rejected)
    save('data/processed/facility_observations.json', tables['barrier_free_facilities.csv'])
    save('data/processed/historical_intercity.json', tables['intercity_passenger_services.csv'])
    save('results/data_audit.json', dict(files=audit, nodes=dict(Counter(n['label'] for n in nodes.values())),
         edges=dict(Counter(e['type'] for e in edges.values())),
         quarantined=dict(Counter(r['reason'] for r in rejected)),
         notes=['Intercity records archived; not used for current routing.',
                'No mapping inferred between incompatible station IDs.',
                'Bus and rail have separate namespaces; walking transfers not inferred.',
                'csv_record is the 1-based data-record index excluding the header.']))
    print('Prepared graph and audit; database unchanged.')


if __name__ == '__main__':
    main()
