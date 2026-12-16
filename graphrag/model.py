"""Opt-in, cached Qwen client. A client-side budget is NOT a billing guarantee."""
import hashlib
import json
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env', override=False)


class ModelUnavailable(RuntimeError):
    pass


def model_enabled():
    return (os.getenv('MODEL_CALLS_ENABLED', 'false').lower() == 'true'
            and (os.getenv('FREE_QUOTA_ONLY_CONFIRMED', 'false').lower() == 'true'
                 or os.getenv('USER_AUTHORIZED_UNVERIFIED_QUOTA', 'false').lower() == 'true'))


def completion(messages):
    model = os.getenv('MODEL_NAME', 'qwen3.8-flash')
    digest = hashlib.sha256(json.dumps([model, messages], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    cache = ROOT / 'results/model_cache' / (digest + '.json')
    if cache.exists():
        result = json.loads(cache.read_text(encoding='utf-8'))
        return dict(result, cache_hit=True)
    if not model_enabled():
        raise ModelUnavailable('未确认服务端仅使用免费额度，模型调用保持关闭。')
    key = os.getenv('DASHSCOPE_API_KEY')
    if not key:
        raise ModelUnavailable('未配置本地模型密钥。')
    with httpx.Client(timeout=45, trust_env=False) as client:
        response = client.post(os.getenv('MODEL_BASE_URL', 'https://dashscope.aliyuncs.com/compatible-mode/v1').rstrip('/')+'/chat/completions',
            headers={'Authorization': 'Bearer '+key}, json={
                'model': model, 'messages': messages, 'temperature': 0,
                'max_tokens': min(int(os.getenv('MODEL_MAX_OUTPUT_TOKENS', '700')), 1000),
                'enable_thinking': False,
            })
    if response.status_code != 200:
        # Never silently switch models, regions, paid modes or retry an exhausted quota.
        raise ModelUnavailable(f'模型调用停止，HTTP {response.status_code}；请检查模型可用性和免费额度。')
    payload = response.json()
    result = {'text': payload['choices'][0]['message']['content'], 'usage': payload.get('usage', {}),
              'model': model, 'cache_hit': False}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result
