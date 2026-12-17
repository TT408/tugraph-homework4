"""Deterministic entity resolution over current TuGraph identities, without merging nodes."""
import re
import unicodedata

# Search normalization only: the official names and graph identities remain unchanged.
SIMPLIFIED = str.maketrans({pair[0]: pair[1] for pair in (
    '覽览 機机 場场 龍龙 羅罗 嶺岭 學学 圍围 東东 紅红 會会 鐘钟 灣湾 鰂鲗 魚鱼 '
    '銅铜 鑼锣 環环 營营 堅坚 調调 藍蓝 觀观 頭头 鑽钻 黃黄 樂乐 烏乌 馬马 恆恒 '
    '門门 車车 廟庙 顯显 徑径 啟启 臺台 錦锦 茘荔 奧奥 寶宝 將将 軍军 窩窝 興兴 '
    '長长 園园 島岛 聖圣 鳴鸣 碼码 豐丰 橋桥 銀银 鳳凤 雲云 輕轻 鐵铁 廠厂 澤泽 '
    '醫医 鍾钟 邊边 榮荣 悅悦 濕湿 頌颂 愛爱 無无 礙碍 設设 線线 轉转 換换 價价 '
    '錢钱 從从 經经 過过 與与 幾几 個个 麼么 裡里 時时 運运 達达 點点 輪轮 費费 '
    '詢询 號号 稱称 資资 訊讯 簡简 體体 據据 升升 降降 電电 梯梯'
).split()})
LINE_NAMES = {
    'AEL': '机场快线', 'DRL': '迪士尼线', 'EAL': '东铁线', 'ISL': '港岛线',
    'KTL': '观塘线', 'TML': '屯马线', 'TCL': '东涌线', 'TKL': '将军澳线',
    'TWL': '荃湾线', 'SIL': '南港岛线',
}


def normalize(text):
    return unicodedata.normalize('NFKC', text).translate(SIMPLIFIED).casefold().strip()


def resolve_stations(question, stations):
    text = normalize(question)
    hits = []
    for station in stations:
        for alias in (station['id'], station.get('code', ''), station['name_zh'], station['name_en']):
            if not alias:
                continue
            word = normalize(alias)
            pattern = re.escape(word)
            if word.isascii():
                pattern = r'(?<![a-z0-9:])' + pattern + r'(?![a-z0-9])'
            for match in re.finditer(pattern, text):
                hits.append((match.start(), match.end(), station, alias == station['id']))
    # Prefer a full name (香港大學) to names contained in it (香港, 大學).
    spans = []
    for start, end, station, explicit in sorted(hits, key=lambda h: (-(h[1]-h[0]), h[0])):
        same = next((g for g in spans if g['start'] == start and g['end'] == end), None)
        if same:
            if station['id'] not in {s['id'] for s in same['candidates']}:
                same['candidates'].append(station)
            continue
        if any(start < g['end'] and end > g['start'] for g in spans):
            continue
        spans.append(dict(start=start, end=end, mention=question[start:end],
                          explicit=explicit, candidates=[station]))
    return sorted(spans, key=lambda g: g['start'])


def physical_key(station):
    # A name match alone is insufficient to join a railway and light-rail station.
    return (station.get('system') or station['id'].split(':')[0], station.get('code') or station['id'])


def ambiguity(groups):
    return any(len({physical_key(s) for s in g['candidates']}) > 1 for g in groups)


def rule_plan(question, groups):
    text = normalize(question)
    if any(w in text for w in ('实时', '几分钟', '多少分钟', '全程无障碍', '几点', '运行时间', '耗时')):
        return {'intent': 'unsupported', 'parameters': {}}
    if any(w in text for w in ('设施', '电梯', '升降机', '无障碍', '轮椅')):
        if groups:
            return {'intent': 'facilities', 'parameters': {'station': groups[0]['candidates'][0]['id']}}
        return {'intent': 'need_station', 'parameters': {}}
    if any(w in text for w in ('票价', '多少钱', '车费', '费用')):
        if len(groups) >= 2:
            return {'intent': 'fare', 'parameters': {'source': groups[0]['candidates'][0]['id'],
                    'target': groups[1]['candidates'][0]['id']}}
        return {'intent': 'need_endpoints', 'parameters': {}}
    if any(w in text for w in ('怎么走', '路线', '路径', '如何去', '怎样去', '换乘', '转乘', '到', '前往', '去', 'route', ' to ')):
        if len(groups) >= 2:
            return {'intent': 'route', 'parameters': {'source': groups[0]['candidates'][0]['id'],
                    'target': groups[1]['candidates'][0]['id'],
                    'objective': 'transfers' if any(w in text for w in ('最少换乘', '少换乘', '最少转乘')) else 'stops'}}
        if any(w in text for w in ('哪些站', '哪些车站', '换乘站')):
            return {'intent': 'interchanges', 'parameters': {}}
        return {'intent': 'need_endpoints', 'parameters': {}}
    for code, name in sorted(LINE_NAMES.items(), key=lambda item: -len(item[1])):
        if name in text or re.search(r'(?<![a-z])'+code.lower()+r'(?![a-z])', text):
            if any(w in text for w in ('站', '途经', '经过', '线路')):
                return {'intent': 'line_stations', 'parameters': {'line': 'MTR:'+code}}
    if groups and (any(w in text for w in ('编号', '代码', '名称', '资料', '信息', '介绍', '站点', '查询车站'))
                   or len(text.rstrip('站')) <= max(len(normalize(s['name_zh'])) for g in groups for s in g['candidates'])):
        return {'intent': 'station_search', 'parameters': {'id': groups[0]['candidates'][0]['id'], 'name': ''}}
    return None
