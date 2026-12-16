"""Local FastAPI application. Start with uvicorn backend.main:app --port 8004."""
import json
import sqlite3
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from algorithms.routes import plan_route
from backend import accounts
from backend.db import query
from backend.retrieval import retrieve
from backend.maintenance import mutate, add_relationship
from graphrag.answer import grounded_answer
from graphrag.model import ModelUnavailable, model_enabled
from graphrag.planner import plan

ROOT = Path(__file__).resolve().parents[1]
app = FastAPI(title='TuGraph 城市轨道交通查询', version='0.1.0')


@app.middleware('http')
async def same_origin(request, call_next):
    # Session cookies cannot authorize cross-origin writes.
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        origin = request.headers.get('origin')
        if origin and origin.rstrip('/') != str(request.base_url).rstrip('/'):
            raise HTTPException(403, 'Cross-origin request rejected')
    return await call_next(request)


def current_user(request: Request):
    user = accounts.identity(request.cookies.get('mtr_session'))
    if not user:
        raise HTTPException(401, '请先登录')
    return user


def administrator(user=Depends(current_user)):
    if user['role'] != 'admin':
        raise HTTPException(403, '需要管理员权限')
    return user


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=12, max_length=200)


class Chat(BaseModel):
    question: str = Field(min_length=1, max_length=800)
    conversation: str = Field(default='default', pattern=r'^[a-zA-Z0-9_-]{1,60}$')
    mode: Literal['baseline', 'full'] = 'baseline'


@app.get('/')
def index():
    return FileResponse(ROOT / 'frontend/index.html')


@app.post('/api/register')
def register(body: Credentials):
    try:
        accounts.create_user(body.username, body.password)
    except (ValueError, sqlite3.IntegrityError):
        raise HTTPException(400, '用户名不可用或账号字段无效')
    return {'status': 'created'}


@app.post('/api/login')
def login(body: Credentials, response: Response):
    token = accounts.login(body.username, body.password)
    if not token:
        raise HTTPException(401, '用户名或密码不正确')
    response.set_cookie('mtr_session', token, httponly=True, samesite='strict', max_age=8*3600)
    return {'status': 'ok'}


@app.post('/api/logout')
def logout(request: Request, response: Response):
    accounts.logout(request.cookies.get('mtr_session', ''))
    response.delete_cookie('mtr_session')
    return {'status': 'ok'}


@app.get('/api/me')
def me(user=Depends(current_user)):
    return user


@app.get('/api/status')
def status(user=Depends(current_user)):
    return {'model_enabled': model_enabled(), 'graph': 'mtr_transport_homework4',
            'database_counts': query('MATCH (n) RETURN count(n) AS vertices'),
            'limitations': ['静态数据不反映列车运行及设施维修状态', '未推断站外步行连接', '没有可靠行程时间字段']}


@app.get('/api/stations')
def stations(user=Depends(current_user)):
    return query("MATCH (s:Station) WHERE s.active='true' RETURN s.id AS id,s.name_zh AS name_zh,s.name_en AS name_en LIMIT 1000")


@app.get('/api/route')
def route(source: str, target: str, objective: Literal['stops', 'transfers']='stops', user=Depends(current_user)):
    retrieved = retrieve('rail_topology', {})
    result = plan_route(retrieved['rows'], source, target, objective)
    if result['status'] == 'ok':
        traversed = set(zip(result['stations'], result['stations'][1:], result['lines']))
        result['rows'] = [r for r in retrieved['rows'] if (r['source'], r['target'], r['line_id']) in traversed]
    result['cypher'] = retrieved['cypher']
    return result


@app.get('/api/fares')
def fares(source: str, target: str, user=Depends(current_user)):
    return retrieve('fare', {'source': source, 'target': target})


@app.get('/api/facilities')
def facilities(station: str, user=Depends(current_user)):
    return dict(retrieve('facilities', {'station': station}),
                limitation='仅证明车站配置该设施，不证明实时可用或全程无障碍。')


@app.get('/api/graph')
def subgraph(station: str, user=Depends(current_user)):
    return query("MATCH (s:Station)-[r:NEXT_TO]->(t:Station) WHERE s.active='true' AND t.active='true' AND (s.id=$id OR t.id=$id) "
                 'RETURN s.id AS source,s.name_zh AS source_name,t.id AS target,t.name_zh AS target_name,r.line_id AS line_id LIMIT 100', {'id': station})


@app.get('/api/history')
def history(conversation: str='default', user=Depends(current_user)):
    return accounts.history(user['id'], conversation)


@app.post('/api/chat')
def chat(body: Chat, user=Depends(current_user)):
    all_stations = stations(user)
    matched = [s for s in all_stations if any(name and name.lower() in body.question.lower()
               for name in (s['id'], s['name_zh'], s['name_en']))]
    previous = accounts.history(user['id'], body.conversation)
    context = previous[-1]['response'].get('context', {}) if previous else {}
    # Explicit follow-up words carry entity context; ordinary unrelated questions do not.
    if not matched and any(word in body.question for word in ('那里', '那裡', '该站', '該站', '它')):
        matched = [s for s in all_stations if s['id'] in context.get('station_ids', [])]
    if any(word in body.question for word in ('分钟', '分鐘', '实时', '實時', '全程无障碍', '全程無障礙')):
        result = {'status': 'cannot_answer', 'answer': '静态图谱不能支持运行时间、实时状态或全程无障碍保证。'}
    else:
        selected = None
        params = {}
        if body.mode == 'full':
            try:
                planned = plan(body.question, matched, context)
                if planned['intent'] != 'cannot_answer':
                    selected, params = planned['intent'], planned['parameters']
            except (ModelUnavailable, ValueError) as exc:
                result = {'status': 'cannot_answer', 'answer': str(exc), 'generation': 'not_executed'}
                accounts.remember(user['id'], body.conversation, body.question, result)
                return result
        elif matched:
            if any(w in body.question for w in ('设施', '設施', '电梯', '電梯', '无障碍', '無障礙')):
                selected, params = 'facilities', {'station': matched[0]['id']}
            elif len(matched) >= 2 and any(w in body.question for w in ('票价', '票價', '多少钱', '多少錢')):
                ordered = sorted(matched, key=lambda s: min((body.question.find(name) for name in (s['id'],s['name_zh'],s['name_en']) if name and name in body.question), default=9999))
                selected, params = 'fare', {'source': ordered[0]['id'], 'target': ordered[1]['id']}
            else:
                selected, params = 'station_search', {'id': matched[0]['id'], 'name': matched[0]['name_zh']}
        if selected:
            if selected == 'route':
                if set(params) != {'source','target','objective'} or params['objective'] not in ('stops','transfers'):
                    raise HTTPException(400, 'Invalid route plan')
                topology = retrieve('rail_topology', {})
                path = plan_route(topology['rows'],params['source'],params['target'],params['objective'])
                keys = set(zip(path.get('stations',[]),path.get('stations',[])[1:],path.get('lines',[])))
                path_rows = [r for r in topology['rows'] if (r['source'],r['target'],r['line_id']) in keys]
                retrieval = dict(cypher=topology['cypher'],parameters=params,rows=path_rows,route=path)
            else:
                retrieval = retrieve(selected, params)
            if body.mode == 'full':
                result = grounded_answer(body.question, retrieval)
            else:
                result = dict(retrieval, status='retrieval_only' if retrieval['rows'] else 'cannot_answer',
                              generation='baseline', answer='下方为实际数据库记录。' if retrieval['rows'] else '图谱没有相关记录，无法回答。')
        else:
            result = {'status': 'cannot_answer', 'answer': '未找到能够确定实体及查询类型的图谱证据，无法回答。'}
    result['context'] = {'station_ids': [s['id'] for s in matched]}
    accounts.remember(user['id'], body.conversation, body.question, result)
    return result


@app.get('/api/admin/users')
def list_users(user=Depends(administrator)):
    with accounts.connect() as db:
        return [dict(row) for row in db.execute('SELECT id,username,role,enabled FROM users ORDER BY id')]


class UserState(BaseModel):
    enabled: bool


@app.post('/api/admin/users/{user_id}')
def user_state(user_id: int, body: UserState, user=Depends(administrator)):
    if user_id == user['id']:
        raise HTTPException(400, '不能在当前会话中禁用自己')
    with accounts.connect() as db:
        cursor = db.execute('UPDATE users SET enabled=? WHERE id=?', (int(body.enabled), user_id))
        if not cursor.rowcount:
            raise HTTPException(404, '用户不存在')
    return {'status': 'updated'}


class Maintenance(BaseModel):
    action: Literal['create', 'update', 'retire', 'restore']
    label: Literal['Station', 'Line', 'Fare', 'Facility']
    id: str = Field(min_length=1, max_length=160)
    properties: dict = Field(default_factory=dict)
    expected_version: int = Field(default=0, ge=0)
    note: str = Field(min_length=1, max_length=1000)


@app.post('/api/admin/knowledge')
def maintenance(body: Maintenance, user=Depends(administrator)):
    try:
        return mutate(user['id'], body.action, body.label, body.id, body.properties, body.expected_version, body.note)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.get('/api/admin/versions')
def versions(user=Depends(administrator)):
    with accounts.connect() as db:
        return [dict(row, payload=json.loads(row['payload'])) for row in
                db.execute('SELECT * FROM maintenance ORDER BY id DESC LIMIT 100')]


class Relationship(BaseModel):
    type: str = Field(min_length=1,max_length=40)
    source_label: str = Field(min_length=1,max_length=40)
    source_id: str = Field(min_length=1,max_length=160)
    target_label: str = Field(min_length=1,max_length=40)
    target_id: str = Field(min_length=1,max_length=160)
    properties: dict = Field(default_factory=dict)
    note: str = Field(min_length=1,max_length=1000)


@app.post('/api/admin/relationships')
def relationship(body: Relationship,user=Depends(administrator)):
    try:
        return add_relationship(user['id'],body.type,body.source_label,body.source_id,
                                body.target_label,body.target_id,body.properties,body.note)
    except ValueError as exc:
        raise HTTPException(409,str(exc))
