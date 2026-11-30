"""库街区（鸣潮）API：用用户粘贴的 token 查询体力/活跃度等今日数据。

接口：POST https://api.kurobbs.com/gamer/widget/game3/getData（APP 桌面小组件数据）
不携带 roleId/serverId 时返回用户在库街区绑定的默认角色。
token 来自库街区 APP 抓包（JWT，被顶号或登录才会失效）。
"""

from __future__ import annotations

import time
import uuid
from typing import Any

import requests

from jdp_common import SETTINGS, save_settings

API_URL = 'https://api.kurobbs.com/gamer/widget/game3/getData'
TIMEOUT = 10


def ensure_devcode() -> str:
    """请求设备标识：首次使用生成一个 32 位 hex 存进设置，之后固定不变。"""
    devcode = str(SETTINGS.get('wuwa_devcode') or '')
    if not devcode:
        devcode = uuid.uuid4().hex
        SETTINGS['wuwa_devcode'] = devcode
        save_settings()
    return devcode


def _headers(token: str) -> dict[str, str]:
    return {
        'token': token,
        'source': 'android',
        'devcode': ensure_devcode(),
        'osversion': 'Android',
        'countrycode': 'CN',
        'model': '23127PN0CC',
        'lang': 'zh-Hans',
        'version': '3.1.2',
        'versioncode': '31020',
        'user-agent': 'okhttp/3.11.0',
        'content-type': 'application/x-www-form-urlencoded',
    }


class WuwaError(Exception):
    """库街区接口异常（message 给 UI 直接展示）。"""


def fetch_widget(token: str) -> dict[str, Any]:
    """拉取今日数据。返回统一结构，失败抛 WuwaError（msg 可直接弹给用户）。"""
    if not token:
        raise WuwaError('未配置库街区 token')
    try:
        resp = requests.post(
            API_URL,
            headers=_headers(token),
            data={'gameId': 3, 'sizeType': 1, 'type': 2},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException as exc:
        raise WuwaError(f'网络请求失败：{exc}') from exc
    except ValueError as exc:
        raise WuwaError(f'返回内容不是 JSON：{resp.text[:120]}') from exc

    code = payload.get('code')
    if code == 220:
        raise WuwaError('token 已失效，请重新抓取粘贴')
    if code != 200:
        raise WuwaError(f'接口返回异常 code={code}：{payload.get("msg") or "未知错误"}')

    data = payload.get('data')
    if not isinstance(data, dict):
        raise WuwaError('接口返回了空数据（可能尚未在库街区绑定角色）')

    def _bar(key: str) -> dict[str, Any]:
        raw = data.get(key) if isinstance(data.get(key), dict) else {}
        refresh = int(raw.get('refreshTimeStamp') or 0)
        return {
            'cur': int(raw.get('cur') or 0),
            'total': int(raw.get('total') or 0),
            'refresh': refresh,  # 回满十位时间戳，0 = 无
        }

    return {
        'role': str(data.get('roleName') or '-'),
        'server': str(data.get('serverName') or ''),
        'sign_in': bool(data.get('hasSignIn')),
        'energy': _bar('energyData'),        # 结晶波片（体力）
        'store': _bar('storeEnergyData'),    # 结晶单质
        'liveness': _bar('livenessData'),    # 每日活跃度（日常）
        'fetch_time': int(time.time()),
    }
