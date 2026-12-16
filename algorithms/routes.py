"""Rail paths over directed NEXT_TO rows retrieved from TuGraph."""
from collections import defaultdict
from heapq import heappop, heappush
from itertools import count


def plan_route(rows, origin, destination, objective='stops'):
    if objective not in ('stops', 'transfers'):
        raise ValueError('objective must be stops or transfers')
    graph = defaultdict(list)
    stations = set()
    for row in rows:
        graph[row['source']].append((row['target'], row['line_id']))
        stations.update((row['source'], row['target']))
    if origin not in stations or destination not in stations:
        return {'status': 'cannot_answer', 'reason': 'station_missing_from_routing_graph'}
    # State includes the arriving line. A station-only visited set loses transfer costs.
    start = (origin, None)
    distances = {start: (0, 0)}
    parents = {}
    serial = count()
    queue = [((0, 0), next(serial), start)]
    end = None
    while queue:
        cost, _, state = heappop(queue)
        if distances.get(state) != cost:
            continue
        station, previous_line = state
        if station == destination:
            end = state
            break
        for target, line in graph[station]:
            transfer = int(previous_line is not None and previous_line != line)
            increment = (1, transfer) if objective == 'stops' else (transfer, 1)
            candidate = (cost[0] + increment[0], cost[1] + increment[1])
            next_state = (target, line)
            if candidate < distances.get(next_state, (float('inf'), float('inf'))):
                distances[next_state] = candidate
                parents[next_state] = state
                heappush(queue, (candidate, next(serial), next_state))
    if end is None:
        return {'status': 'cannot_answer', 'reason': 'no_directed_rail_path'}
    states = [end]
    while states[-1] != start:
        states.append(parents[states[-1]])
    states.reverse()
    lines = [state[1] for state in states[1:]]
    transfers = [states[i][0] for i in range(1, len(states)-1) if lines[i-1] != lines[i]]
    return dict(status='ok', objective=objective, stations=[s[0] for s in states],
                lines=lines, stops=len(lines), transfer_stations=transfers,
                transfers=len(transfers), fare=None, travel_minutes=None,
                limitation='Static topology only; fare requires a separate OD lookup. No journey time available.')
