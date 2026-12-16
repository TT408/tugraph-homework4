"""TuGraph autocommit Bolt access; graph is fixed by configuration."""
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env', override=False)
GRAPH = os.getenv('TUGRAPH_GRAPH', 'mtr_transport_homework4')


def get_driver():
    if GRAPH != 'mtr_transport_homework4':
        raise ValueError('This application must use its isolated homework4 graph')
    uri = os.environ.get('TUGRAPH_URI')
    password = os.environ.get('TUGRAPH_PASSWORD')
    if not uri or not password:
        raise RuntimeError('Configure TUGRAPH_URI and TUGRAPH_PASSWORD in the local .env')
    return GraphDatabase.driver(uri, auth=(os.getenv('TUGRAPH_USER', 'admin'), password))


def query(cypher, parameters=None):
    with get_driver() as driver:
        with driver.session(database=GRAPH, fetch_size=-1) as session:
            return [record.data() for record in session.run(cypher, parameters or {})]


def decode_properties(value):
    return json.loads(value) if isinstance(value, str) else value


def read_node(label, identity):
    """Project schema-owned fields explicitly: TuGraph properties() may emit
    non-JSON strings when a STRING property itself contains JSON evidence.
    """
    schema = json.loads((ROOT / 'schema/actual_schema.json').read_text(encoding='utf-8'))
    definitions = json.loads(schema[0]['schema'])['schema']
    definition = next((d for d in definitions if d['label'] == label and d['type'] == 'VERTEX'), None)
    if definition is None or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', label):
        raise ValueError('Unknown node label')
    names = [p['name'] for p in definition['properties']]
    if not all(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name) for name in names):
        raise ValueError('Invalid schema property name')
    projection = ','.join('n.'+name+' AS '+name for name in names)
    rows = query(f'MATCH (n:{label}) WHERE n.id=$id RETURN '+projection, {'id': identity})
    return rows[0] if rows else None
