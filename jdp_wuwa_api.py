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
SIGNIN_URL = 'https://api.kurobbs.com/user/signIn'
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

    # 九项今日数据（今日数据页展示）：体力/单质/活跃/战歌/千道门扉/深塔/冥歌海墟/电台等
    bars: list[dict[str, Any]] = []
    seen: set[str] = set()
    candidates: list[Any] = [data.get(k) for k in
                             ('energyData', 'storeEnergyData', 'livenessData',
                              'weeklyData', 'weeklyRougeData', 'towerData',
                              'slashTowerData')] + list(data.get('battlePassData') or [])
    for raw in candidates:
        if not isinstance(raw, dict) or not raw.get('name'):
            continue
        name = str(raw.get('name'))
        if name in seen:
            continue
        seen.add(name)
        bars.append({'name': name,
                     'cur': int(raw.get('cur') or 0),
                     'total': int(raw.get('total') or 0),
                     'refresh': int(raw.get('refreshTimeStamp') or 0),
                     'expire': int(raw.get('expireTimeStamp') or 0)})

    return {
        'role': str(data.get('roleName') or '-'),
        'server': str(data.get('serverName') or ''),
        'sign_in': bool(data.get('hasSignIn')),
        'energy': _bar('energyData'),        # 结晶波片（体力）
        'store': _bar('storeEnergyData'),    # 结晶单质
        'liveness': _bar('livenessData'),    # 每日活跃度（日常）
        'bars': bars,                        # 全部数据条（今日数据页）
        'fetch_time': int(time.time()),
    }


def sign_in(token: str) -> dict[str, Any]:
    """库街区社区签到（每日奖励）。返回 {msg, days, rewards}，失败抛 WuwaError。"""
    if not token:
        raise WuwaError('未配置库街区 token')
    try:
        resp = requests.post(SIGNIN_URL, headers=_headers(token),
                             data={'gameId': 3}, timeout=TIMEOUT)
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException as exc:
        raise WuwaError(f'网络请求失败：{exc}') from exc
    except ValueError as exc:
        raise WuwaError(f'返回内容不是 JSON：{resp.text[:120]}') from exc

    code = payload.get('code')
    if code == 220:
        raise WuwaError('token 已失效，请重新登录该账号')
    if code == 1511:
        return {'msg': '今日已签到', 'days': 0, 'rewards': []}
    if code != 200:
        raise WuwaError(f'签到失败：{payload.get("msg") or code}')

    result = payload.get('data') if isinstance(payload.get('data'), dict) else {}
    rewards = []
    for item in (result.get('gainVoList') or []):
        if isinstance(item, dict):
            name = str(item.get('rewardName') or item.get('name') or '奖励')
            count = item.get('count') or item.get('num') or 1
            rewards.append(f'{name}×{count}')
    return {'msg': '签到成功', 'days': int(result.get('continueDays') or 0),
            'rewards': rewards}


# --------------------------------------------------------------------------- #
# 多账号：SETTINGS['wuwa_accounts'] = [{name, token}]，wuwa_token = 当前账号
# --------------------------------------------------------------------------- #
def get_accounts() -> list[dict[str, str]]:
    """读取账号列表；旧版只有一个 wuwa_token 时自动迁入。"""
    accs = [a for a in (SETTINGS.get('wuwa_accounts') or [])
            if isinstance(a, dict) and a.get('token')]
    if not accs:
        token = str(SETTINGS.get('wuwa_token') or '')
        if token:
            accs = [{'name': '', 'token': token}]
    return [{'name': str(a.get('name') or ''), 'token': str(a['token'])} for a in accs]


def set_accounts(accs: list[dict[str, str]]) -> None:
    SETTINGS['wuwa_accounts'] = list(accs)
    save_settings()


def switch_account(token: str) -> None:
    """切换当前账号（首页卡片/今日数据用 wuwa_token）。"""
    SETTINGS['wuwa_token'] = token
    save_settings()


def remove_account(token: str) -> list[dict[str, str]]:
    """删除账号；若删的是当前账号，当前身份自动切到剩余第一个（没有则清空）。"""
    accs = [a for a in get_accounts() if a['token'] != token]
    set_accounts(accs)
    if str(SETTINGS.get('wuwa_token') or '') == token:
        SETTINGS['wuwa_token'] = accs[0]['token'] if accs else ''
        save_settings()
    return accs


def save_account(token: str, name: str = '') -> None:
    """添加账号（已存在则更新名字）。登录成功后调用。"""
    accs = get_accounts()
    for a in accs:
        if a['token'] == token:
            if name:
                a['name'] = name
            set_accounts(accs)
            return
    accs.append({'name': name, 'token': token})
    set_accounts(accs)
