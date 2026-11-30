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
SMS_URL = 'https://api.kurobbs.com/user/getSmsCode'
LOGIN_URL = 'https://api.kurobbs.com/user/sdkLogin'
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
        **_login_headers(),
        'content-type': 'application/x-www-form-urlencoded',
    }


def _login_headers() -> dict[str, str]:
    """APP 端公共请求头（发码/登录/查数据同套，devCode 贯穿发码与登录）。"""
    return {
        'source': 'android',
        'devcode': ensure_devcode(),
        'osversion': 'Android',
        'distinct_id': ensure_devcode(),
        'countrycode': 'CN',
        'model': '23127PN0CC',
        'lang': 'zh-Hans',
        'version': '3.1.2',
        'versioncode': '31020',
        'channelid': '2',
        'user-agent': 'okhttp/3.11.0',
        'accept-encoding': 'gzip',
    }


def send_sms(mobile: str, geetest_json: str = '') -> str:
    """发送短信验证码。返回 'sent'（已发送）或 'need_geetest'（需过极验滑块）。

    geeTestData 可为空：先空发，服务器要求极验时（data.geeTest=true）再走滑块。
    """
    try:
        resp = requests.post(SMS_URL, headers=_login_headers(), timeout=TIMEOUT,
                             data={'mobile': str(mobile),
                                   **({'geeTestData': geetest_json} if geetest_json else {})})
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException as exc:
        raise WuwaError(f'网络请求失败：{exc}') from exc
    except ValueError as exc:
        raise WuwaError(f'返回内容不是 JSON：{resp.text[:120]}') from exc

    if payload.get('code') == 242:
        raise WuwaError('发送验证码太频繁，请稍后再试')
    if payload.get('code') != 200:
        raise WuwaError(f'发送验证码失败：{payload.get("msg") or payload.get("code")}')
    data = payload.get('data') if isinstance(payload.get('data'), dict) else {}
    return 'need_geetest' if data.get('geeTest') else 'sent'


def sms_login(mobile: str, sms_code: str) -> str:
    """手机号 + 验证码登录，返回库街区 token（JWT）。

    注意：APP 端同一账号只能有一个登录态，登录后库街区 APP 需重新登录。
    """
    try:
        resp = requests.post(
            LOGIN_URL, headers=_login_headers(), timeout=TIMEOUT,
            data={'mobile': str(mobile), 'devCode': ensure_devcode(),
                  'code': str(sms_code), 'gameList': ''})
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException as exc:
        raise WuwaError(f'网络请求失败：{exc}') from exc
    except ValueError as exc:
        raise WuwaError(f'返回内容不是 JSON：{resp.text[:120]}') from exc

    if payload.get('code') != 200:
        msg = str(payload.get('msg') or '')
        raise WuwaError(f'登录失败：{msg or payload.get("code")}'
                        + ('（验证码错误或已过期）' if payload.get('code') == -130 else ''))
    data = payload.get('data') if isinstance(payload.get('data'), dict) else {}
    token = str(data.get('token') or '')
    if not token:
        raise WuwaError('登录返回中没有 token，请重试')
    return token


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
