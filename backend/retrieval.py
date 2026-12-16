"""Read-only query catalogue; the model selects an intent and supplies parameters.

No model-authored Cypher is accepted for execution. Every returned Cypher string
is an exact server-owned template, so writes, procedures and extra statements
cannot enter through natural-language input.
"""
import json
from pathlib import Path

from backend.db import query

CATALOGUE = json.loads((Path(__file__).resolve().parents[1] / 'queries/retrieval.json').read_text(encoding='utf-8'))
PARAMETERS = {
    'rail_topology': set(), 'station_search': {'id', 'name'},
    'line_stations': {'line'}, 'fare': {'source', 'target'},
    'facilities': {'station'}, 'bus_stops': {'route'},
    'station_degree': set(), 'interchanges': set(),
    'two_hops': {'source'}, 'line_connections': set(),
}


def retrieve(intent, parameters):
    if intent not in CATALOGUE or not isinstance(parameters, dict):
        raise ValueError('Unsupported query intent')
    if set(parameters) != PARAMETERS[intent]:
        raise ValueError('Incorrect query parameters')
    if any(not isinstance(value, str) or len(value) > 160 for value in parameters.values()):
        raise ValueError('Parameters must be bounded strings')
    cypher = CATALOGUE[intent]
    return {'cypher': cypher, 'parameters': parameters, 'rows': query(cypher, parameters)}
