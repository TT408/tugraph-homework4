"""Typed admin mutations with optimistic versions, soft retirement and audit.

This deliberately does not accept Cypher, labels or field names from a model.
Only independent homework4 data can be targeted through backend.db.
"""
import hashlib
import json
import time
import threading
from pathlib import Path

from backend.accounts import connect
from backend.db import query, read_node

ROOT = Path(__file__).resolve().parents[1]
LABELS = {'Station', 'Line', 'Fare', 'Facility'}
RELATION_LOCK = threading.Lock()


def add_relationship(user_id, kind, source_label, source_id, target_label, target_id, properties, note):
    """Incremental, source-labelled relationship insertion with duplicate checks."""
    schema = json.loads((ROOT / 'schema/actual_schema.json').read_text(encoding='utf-8'))
    definitions = json.loads(schema[0]['schema'])['schema']
    definition = next((d for d in definitions if d['label']==kind and d['type']=='EDGE'),None)
    if not definition or [source_label,target_label] not in definition['constraints']:
        raise ValueError('Relationship endpoint labels violate actual graph schema')
    if not note.strip() or not read_node(source_label,source_id) or not read_node(target_label,target_id):
        raise ValueError('Source explanation and existing endpoints are required')
    fields = {p['name']:p['type'] for p in definition['properties'] if p['name']!='evidence'}
    if set(properties)!=set(fields):
        raise ValueError('Relationship fields must exactly match the actual schema')
    for key,value in properties.items():
        if fields[key]=='INT64' and (not isinstance(value,int) or isinstance(value,bool)):
            raise ValueError('Expected an integer relationship field')
        if fields[key]=='STRING' and (not isinstance(value,str) or len(value)>3000):
            raise ValueError('Expected bounded text relationship field')
    with RELATION_LOCK:
        pattern=f'(s:{source_label})-[r:{kind}]->(t:{target_label})'
        params={'source':source_id,'target':target_id}
        existing=query(f'MATCH {pattern} WHERE s.id=$source AND t.id=$target RETURN r.evidence AS evidence LIMIT 1',params)
        if existing:
            raise ValueError('Relationship already exists; review original evidence rather than creating a duplicate')
        payload=json.dumps(dict(type=kind,source=source_id,target=target_id,properties=properties,note=note),ensure_ascii=False,sort_keys=True)
        with connect() as db:
            change=db.execute('INSERT INTO maintenance(user_id,action,payload,created,status) VALUES(?,?,?,?,?)',
                              (user_id,'create_relationship',payload,time.time(),'pending')).lastrowid
        proof=json.dumps([dict(file='local_user_update',csv_record=change,sha256=hashlib.sha256(payload.encode()).hexdigest(),
                         source_type='user_update',official_fact=False,note=note)],ensure_ascii=False)
        fields_sql=','.join(key+':$'+key for key in properties)
        fields_sql=(fields_sql+',' if fields_sql else '')+'evidence:$evidence'
        try:
            rows=query(f'MATCH (s:{source_label}),(t:{target_label}) WHERE s.id=$source AND t.id=$target '
                       f'CREATE (s)-[:{kind} {{{fields_sql}}}]->(t) RETURN s.id AS source,t.id AS target',dict(params,**properties,evidence=proof))
            if not rows:
                raise ValueError('Endpoints disappeared before insertion')
            with connect() as db:db.execute('UPDATE maintenance SET status=? WHERE id=?',('applied',change))
            return dict(status='applied',change_id=change,rows=rows)
        except Exception:
            with connect() as db:db.execute('UPDATE maintenance SET status=? WHERE id=?',('failed_or_uncertain',change))
            raise


def mutate(user_id, action, label, identity, properties, expected_version, note):
    if label not in LABELS or action not in ('create', 'update', 'retire', 'restore'):
        raise ValueError('Unsupported maintenance operation')
    if not identity or len(identity) > 160 or not note.strip():
        raise ValueError('An ID and a source/update explanation are required')
    if any(k in properties for k in ('id', 'active', 'version', 'evidence')):
        raise ValueError('Protected fields cannot be directly changed')
    prepared = json.loads((ROOT / 'data/processed/nodes.json').read_text(encoding='utf-8'))
    example = next(n for n in prepared if n['label'] == label)
    allowed = set(example['properties'])
    if not set(properties) <= allowed:
        raise ValueError('Unknown property fields')
    old = read_node(label, identity)
    if action == 'create' and old is not None:
        raise ValueError('Duplicate primary ID')
    if action != 'create' and (old is None or old.get('version') != expected_version):
        raise ValueError('Missing record or stale version; reload before editing')
    if action == 'create' and set(properties) != allowed:
        raise ValueError('Create requires the complete label property set')
    clean = {}
    for key, value in properties.items():
        sample = example['properties'][key]
        if isinstance(sample, dict):
            if not isinstance(value, dict):
                raise ValueError(f'{key} must be an object')
            clean[key] = json.dumps(value, ensure_ascii=False, sort_keys=True)
        elif not isinstance(value, str) or len(value) > 3000:
            raise ValueError(f'{key} must be bounded text')
        else:
            clean[key] = value
    if label == 'Fare' and 'amounts' in properties:
        from decimal import Decimal, InvalidOperation
        for amount in properties['amounts'].values():
            if amount is not None:
                try:
                    number = Decimal(str(amount))
                except InvalidOperation as exc:
                    raise ValueError('Invalid fare value') from exc
                if not number.is_finite() or number < 0:
                    raise ValueError('Fare must be finite and nonnegative')
    # Exact-name matching is a duplicate warning; identity remains the primary key.
    if action == 'create' and label == 'Station':
        duplicate = query('MATCH (n:Station) WHERE n.name_zh=$name RETURN n.id AS id LIMIT 20', {'name': properties['name_zh']})
        if duplicate:
            raise ValueError('Station name already exists; review entity matching before creating a duplicate')
    document = dict(action=action, label=label, id=identity, before=old, requested=properties,
                    expected_version=expected_version, note=note)
    encoded = json.dumps(document, ensure_ascii=False, sort_keys=True)
    with connect() as db:
        cursor = db.execute('INSERT INTO maintenance(user_id,action,payload,created,status) VALUES(?,?,?,?,?)',
                            (user_id, action, encoded, time.time(), 'pending'))
        change_id = cursor.lastrowid
    proof = json.dumps([dict(file='local_user_update', csv_record=change_id,
        sha256=hashlib.sha256(encoded.encode()).hexdigest(), source_type='user_update',
        note=note, official_fact=False)], ensure_ascii=False)
    try:
        if action == 'create':
            new = dict(clean, id=identity, active='true', version=1, evidence=proof)
            assignments = ','.join(f'{key}:${key}' for key in new)
            rows = query(f'CREATE (n:{label} {{{assignments}}}) RETURN n.id AS id', new)
        else:
            new = dict(clean, evidence=proof, version=expected_version+1)
            if action == 'retire':
                new['active'] = 'false'
            if action == 'restore':
                new['active'] = 'true'
            assignments = ','.join(f'n.{key}=${key}' for key in new)
            rows = query(f'MATCH (n:{label}) WHERE n.id=$id AND n.version=$expected '
                         f'SET {assignments} RETURN n.id AS id', dict(new, id=identity, expected=expected_version))
        if not rows:
            raise ValueError('Concurrent modification detected; no matching version updated')
        after = read_node(label, identity)
        with connect() as db:
            db.execute('UPDATE maintenance SET status=? WHERE id=?', ('applied', change_id))
        return dict(change_id=change_id, status='applied', after=after,
                    limitation='Retirement is logical; original records remain in the version audit. New standalone nodes require explicitly sourced relationships before routing.')
    except Exception:
        with connect() as db:
            db.execute('UPDATE maintenance SET status=? WHERE id=?', ('failed_or_uncertain', change_id))
        raise
