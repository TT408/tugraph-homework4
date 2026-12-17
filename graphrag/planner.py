"""Schema-aware natural language to a closed Cypher catalogue."""
import json

from backend.db import query
from backend.retrieval import CATALOGUE, PARAMETERS
from graphrag.model import completion


def plan(question, station_candidates, context):
    actual_schema = query('CALL dbms.graph.getGraphSchema()')
    catalogue = dict(CATALOGUE, route='Use rail_topology then a local shortest-path algorithm; parameters source, target, objective (stops or transfers)')
    result = completion([
        {'role': 'system', 'content': '将交通问题转换为JSON查询计划，只输出JSON：'
         '{"intent":"目录中的名字","parameters":{...}}。不支持则intent为cannot_answer且parameters为空。'
         '只允许目录查询，不能写Cypher或修改数据。使用候选中的确切实体ID，不得编造。'
         '无法用目录表达的时间、实时状态、全程无障碍等问题应拒答。'},
        {'role': 'user', 'content': json.dumps(dict(question=question, schema=actual_schema,
            catalogue=catalogue, required_parameters=dict({k: sorted(v) for k,v in PARAMETERS.items()},route=['source','target','objective']),
            candidates=station_candidates, context=context), ensure_ascii=False)},
    ])
    parsed = json.loads(result['text'])
    if not isinstance(parsed, dict):
        raise ValueError('模型计划必须为JSON对象')
    if set(parsed) != {'intent', 'parameters'}:
        raise ValueError('Invalid model query plan')
    if not isinstance(parsed['intent'], str) or (parsed['intent'] != 'cannot_answer' and parsed['intent'] not in catalogue):
        raise ValueError('Unknown query intent')
    params = parsed['parameters']
    if not isinstance(params, dict):
        raise ValueError('Query parameters must be an object')
    if parsed['intent'] == 'station_search':
        # A station lookup may identify by ID OR name. Empty the unused operand
        # rather than executing a template with an unbound parameter.
        params.setdefault('id', '')
        params.setdefault('name', '')
    if parsed['intent'] == 'route':
        if set(params) != {'source', 'target', 'objective'} or params.get('objective') not in ('stops', 'transfers'):
            raise ValueError('路线计划缺少起终点或包含无效规划目标')
    valid_ids = {s['id'] for s in station_candidates}
    for field in ('station', 'source', 'target', 'id'):
        if field in params and (params[field] or field != 'id'):
            if not isinstance(params[field], str) or params[field] not in valid_ids:
                raise ValueError('无法将'+field+'解析为已识别的真实站点ID，请明确起终点或车站')
    if parsed['intent'] == 'station_search' and not params.get('id'):
        named = [s for s in station_candidates if params.get('name') in (s['name_zh'], s['name_en'])]
        if not named:
            raise ValueError('车站名称不在已识别候选中')
    if 'line' in params:
        if not isinstance(params['line'], str) or not query(
                "MATCH (l:Line) WHERE l.id=$id AND l.active='true' RETURN l.id AS id LIMIT 1", {'id': params['line']}):
            raise ValueError('未识别到真实有效的线路，请提供线路名称或ID')
    if parsed['intent'] in PARAMETERS:
        if set(params) != PARAMETERS[parsed['intent']]:
            raise ValueError('Incorrect query-plan parameters')
        if any(not isinstance(v, str) or len(v)>160 for v in params.values()):
            raise ValueError('Invalid query-plan parameter value')
    return parsed
