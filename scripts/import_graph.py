"""Explicit initial import into an empty homework4 graph.

Run prepare_data.py first. Other homework graphs are never selected for writes.
Existing labels abort before any schema change. No deletion or schema alteration.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.db import GRAPH, get_driver


def literal(value):
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, int):
        return str(value)
    # TuGraph accepts single quoted string literals. Escape slashes and quotes.
    return "'" + str(value).replace('\\', '\\\\').replace("'", "\\'").replace('\n', '\\n').replace('\r', '\\r') + "'"


def fields(record):
    props = dict(record['properties'])
    props['evidence'] = json.dumps(record['evidence'], ensure_ascii=False, sort_keys=True)
    for name, value in list(props.items()):
        if isinstance(value, (dict, list)):
            props[name] = json.dumps(value, ensure_ascii=False, sort_keys=True)
        if value is None:
            raise ValueError(f'Null top-level property: {name}')
    if 'label' in record:
        props['id'] = record['id']
        props['active'] = 'true'
        props['version'] = 1
    return props


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true', help='Explicitly create/append homework4 records')
    args = parser.parse_args()
    if not args.apply:
        parser.error('Database writes require --apply. No changes made.')
    nodes = json.loads((ROOT / 'data/processed/nodes.json').read_text(encoding='utf-8'))
    edges = json.loads((ROOT / 'data/processed/edges.json').read_text(encoding='utf-8'))
    labels = {}
    constraints = {}
    rel_fields = {}
    for n in nodes:
        props = fields(n)
        types = {k: ('INT64' if isinstance(v, int) and not isinstance(v, bool) else 'STRING') for k, v in props.items()}
        if n['label'] in labels and labels[n['label']] != types:
            raise ValueError('Inconsistent node property schema')
        labels[n['label']] = types
    for e in edges:
        constraints.setdefault(e['type'], set()).add((e['source']['label'], e['target']['label']))
        types = {k: ('INT64' if isinstance(v, int) and not isinstance(v, bool) else 'STRING') for k, v in fields(e).items()}
        if e['type'] in rel_fields and rel_fields[e['type']] != types:
            raise ValueError('Inconsistent edge property schema')
        rel_fields[e['type']] = types
    with get_driver() as driver:
        with driver.session(database='default', fetch_size=-1) as session:
            existing_graphs = list(session.run('CALL dbms.graph.listGraphs()'))
            if not any(GRAPH == value for record in existing_graphs for value in record.values()):
                session.run("CALL dbms.graph.createGraph($name,$description,10)",
                            name=GRAPH, description='Homework4 official MTR data; isolated graph').consume()
        with driver.session(database=GRAPH, fetch_size=-1) as session:
            def run(statement, params=None):
                return [r.data() for r in session.run(statement, params or {})]

            # Preflight the whole schema before creating any labels.
            existing_vertices = {v for r in run('CALL db.vertexLabels()') for v in r.values() if isinstance(v, str)}
            existing_edges = {v for r in run('CALL db.edgeLabels()') for v in r.values() if isinstance(v, str)}
            if existing_vertices or existing_edges:
                raise RuntimeError('Initial import requires an empty homework4 graph; inspect existing data before resuming. No deletion performed.')
            for kind, definitions, present in [('vertex', labels, existing_vertices), ('edge', rel_fields, existing_edges)]:
                for label, definitions_for_label in definitions.items():
                    args_sql = []
                    for key, datatype in definitions_for_label.items():
                        args_sql += [literal(key), literal(datatype), 'false']
                    if kind == 'vertex':
                        statement = f'CALL db.createVertexLabel({literal(label)},\'id\',' + ','.join(args_sql) + ')'
                    else:
                        pairs = json.dumps(sorted(constraints[label]))
                        statement = f'CALL db.createEdgeLabel({literal(label)},{literal(pairs)},' + ','.join(args_sql) + ')'
                    run(statement)
            for offset in range(0, len(nodes), 200):
                patterns = []
                for n in nodes[offset:offset+200]:
                    props = ','.join(k + ':' + literal(v) for k, v in fields(n).items())
                    patterns.append(f'(:{n["label"]} {{{props}}})')
                run('CREATE ' + ','.join(patterns))
            for offset in range(0, len(edges), 40):
                matches, creates = [], []
                for index, e in enumerate(edges[offset:offset+40]):
                    source, target = e['source'], e['target']
                    matches += [f'(s{index}:{source["label"]} {{id:{literal(source["id"])}}})',
                                f'(t{index}:{target["label"]} {{id:{literal(target["id"])}}})']
                    props = ','.join(k + ':' + literal(v) for k, v in fields(e).items())
                    creates.append(f'(s{index})-[:{e["type"]} {{{props}}}]->(t{index})')
                run('MATCH ' + ','.join(matches) + ' CREATE ' + ','.join(creates))
            actual = {'vertices': run('MATCH (n) RETURN count(n) AS count'),
                      'edges': run('MATCH ()-[r]->() RETURN count(r) AS count')}
            if actual['vertices'] != [{'count': len(nodes)}] or actual['edges'] != [{'count': len(edges)}]:
                raise RuntimeError('Import counts differ from prepared graph; inspect graph, do not delete automatically')
            (ROOT / 'logs/import.json').write_text(json.dumps(actual, indent=2), encoding='utf-8')
            print('Imported and count-checked isolated homework4 graph.')


if __name__ == '__main__':
    main()
