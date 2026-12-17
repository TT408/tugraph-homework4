"""Business-aware retrieval and readable, evidence-bound answers for the chat UI."""
from itertools import product

from algorithms.routes import plan_route
from backend.retrieval import retrieve
from backend.understanding import LINE_NAMES, normalize


def candidates(identity, groups):
    for group in groups:
        if identity in {s['id'] for s in group['candidates']}:
            return [s['id'] for s in group['candidates']]
    return [identity]


def retrieve_plan(intent, parameters, groups):
    if intent == 'route':
        topology = retrieve('rail_topology', {})
        options = []
        for source, target in product(candidates(parameters['source'], groups), candidates(parameters['target'], groups)):
            result = plan_route(topology['rows'], source, target, parameters['objective'])
            if result['status'] != 'ok':
                continue
            keys = set(zip(result['stations'], result['stations'][1:], result['lines']))
            rows = [r for r in topology['rows'] if (r['source'], r['target'], r['line_id']) in keys]
            if not rows and source == target:
                rows = retrieve('station_search', {'id': source, 'name': ''})['rows']
            options.append(dict(result, source=source, target=target, rows=rows))
        if not options:
            return dict(cypher=topology['cypher'], parameters=parameters, rows=[],
                        route={'status': 'cannot_answer', 'reason': 'no_directed_rail_path'})
        key = (lambda r: (r['transfers'], r['stops'])) if parameters['objective']=='transfers' else (lambda r: (r['stops'], r['transfers']))
        options.sort(key=key)
        return dict(cypher=topology['cypher'], parameters=parameters, rows=options[0]['rows'],
                    route=options[0], route_options=options,
                    resolution='同系统同站代码的多个票务ID分别计算，只使用真实边；未增加任何跨ID连接。')
    combinations = [parameters]
    if intent in ('facilities', 'station_search', 'two_hops'):
        field = {'facilities': 'station', 'station_search': 'id', 'two_hops': 'source'}[intent]
        combinations = [dict(parameters, **{field: identity}) for identity in candidates(parameters[field], groups)]
    elif intent == 'fare':
        combinations = [dict(source=a, target=b) for a,b in product(candidates(parameters['source'], groups), candidates(parameters['target'], groups))]
    rows = []
    executions = []
    for params in combinations:
        result = retrieve(intent, params)
        executions.append(dict(cypher=result['cypher'], parameters=params, row_count=len(result['rows'])))
        for row in result['rows']:
            rows.append(dict(row, resolved_parameters=params))
    return dict(cypher=executions[0]['cypher'], parameters=parameters, executions=executions, rows=rows)


def summarize(intent, result, stations):
    names = {s['id']: s['name_zh'] for s in stations}
    def station(identity):
        return names.get(identity, identity) + '（' + identity + '）'
    rows = result['rows']
    if not rows:
        if intent == 'route':
            return '已识别起终点，但当前有向铁路图中没有找到连接路径。数据可能缺少站外步行或跨票务ID的换乘边；这不代表现实中无法到达。请在路径规划页面核对站点ID。'
        return '已识别查询对象，但当前图谱未返回匹配记录。不能据此推断票价为零或车站没有设施。可查看下方查询参数和来源覆盖范围。'
    if intent == 'route':
        r = result['route']
        segments = []
        for i, identity in enumerate(r['stations']):
            segments.append(station(identity))
            if i < len(r['lines']):
                line = r['lines'][i]
                segments.append(' — '+LINE_NAMES.get(line.split(':')[-1], line)+' → ')
        return ('按'+('最少换乘' if r['objective']=='transfers' else '最少站间数')+'规划：'+str(r['stops'])+'个站间，'+str(r['transfers'])+'次换乘。\n'
                + ''.join(segments) + '\n换乘站：'+('、'.join(station(s) for s in r['transfer_stations']) or '无需换乘')
                +'。\n仅依据静态拓扑，不提供实际耗时。完整OD票价需单独查询；未推断缺失步行连接。')
    if intent == 'facilities':
        lines = []
        seen = set()
        for row in rows:
            identity = row['resolved_parameters']['station']
            entry = station(identity)+'：'+row['facility']+('；位置：'+row['location'] if row.get('location') else '')
            if entry not in seen:
                seen.add(entry); lines.append(entry)
        return '查到以下设施配置记录：\n'+'\n'.join(lines[:30])+('\n其余记录见下方证据。' if len(lines)>30 else '')+'\n设施配置不代表实时可用，也不能保证全程无障碍。'
    if intent == 'fare':
        lines = []
        for row in rows:
            import json
            amounts = json.loads(row['amounts']) if isinstance(row['amounts'], str) else row['amounts']
            params = row['resolved_parameters']
            values = '；'.join(k+'：'+('未提供' if v is None or v=='' else str(v)+' 港币') for k,v in amounts.items())
            lines.append(station(params['source'])+' → '+station(params['target'])+'\n'+values)
        return '按官方OD记录分别列出，原始字段区分乘客及支付方式，不合并不同票务方案：\n'+'\n'.join(lines)
    if intent in ('station_search', 'line_stations'):
        return ('查到以下站点'+('（列表未声明行车顺序）' if intent=='line_stations' else '')+'：\n'+'\n'.join(station(r['id'])+' / '+r.get('name_en','') for r in rows))
    if intent == 'interchanges':
        return '以下车站关联多条线路（关联数量不代表换乘便捷程度）：\n'+'\n'.join(str(r.get('station',r['id']))+'：'+str(r['line_count'])+'条线路' for r in rows if r['line_count']>1)
    return '已检索到'+str(len(rows))+'条图谱记录。具体实体、关联及来源见下方证据。'
