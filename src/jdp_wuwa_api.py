"""库街区（鸣潮）API：登录、查体力/活跃度等今日数据、签到、数据缓存。

数据接口：POST https://api.kurobbs.com/gamer/widget/game3/getData（APP 桌面小组件数据）
不携带 roleId/serverId 时返回用户在库街区绑定的默认角色。
签到接口：POST https://api.kurobbs.com/encourage/signIn/v2（需角色三件套）。
token 来自手机验证码登录（JWT，被顶号或重新登录才会失效）。
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any

import requests

from jdp_common import BASE_DIR, SETTINGS, read_json, save_settings

API_URL = 'https://api.kurobbs.com/gamer/widget/game3/getData'
API_REFRESH_URL = 'https://api.kurobbs.com/gamer/widget/game3/refresh'
SMS_URL = 'https://api.kurobbs.com/user/getSmsCode'
LOGIN_URL = 'https://api.kurobbs.com/user/sdkLogin'
SIGNIN_URL = 'https://api.kurobbs.com/encourage/signIn/v2'
SIGNIN_INFO_URL = 'https://api.kurobbs.com/encourage/signIn/initSignInV2'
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
    """拉取今日数据。返回统一结构，失败抛 WuwaError（msg 可直接弹给用户）。

    优先 /gamer/widget/game3/refresh（服务器现算，数据实时）；getData 端点
    返回的是服务端缓存快照（可能滞后数小时），仅作降级备用。
    """
    if not token:
        raise WuwaError('未配置库街区 token')
    last_code = None
    last_msg = ''
    for url in (API_REFRESH_URL, API_URL):
        try:
            resp = requests.post(
                url,
                headers=_headers(token),
                data={'gameId': 3, 'sizeType': 1, 'type': 2},
                timeout=TIMEOUT,
            )
            resp.raise_for_status()
            payload = resp.json()
        except requests.RequestException as exc:
            last_msg = f'网络请求失败：{exc}'
            continue  # refresh 失败降级 getData
        except ValueError as exc:
            last_msg = f'返回内容不是 JSON：{resp.text[:120]}'
            continue

        code = payload.get('code')
        if code == 220:
            raise WuwaError('token 已失效，请重新登录该账号')
        if code == 200 and isinstance(payload.get('data'), dict):
            return _parse_widget(payload['data'])
        last_code, last_msg = code, str(payload.get('msg') or '未知错误')

    if last_code == 220:
        raise WuwaError('token 已失效，请重新登录该账号')
    raise WuwaError(f'接口返回异常 code={last_code}：{last_msg}')


def _parse_widget(data: dict[str, Any]) -> dict[str, Any]:
    """把接口返回的 data 对象解析成统一结构（widget 数据 → 页面展示字段）。"""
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
        'role_id': str(data.get('roleId') or ''),
        'user_id': str(data.get('userId') or ''),
        'server_id': str(data.get('serverId') or ''),
        'sign_in': bool(data.get('hasSignIn')),
        'energy': _bar('energyData'),        # 结晶波片（体力）
        'store': _bar('storeEnergyData'),    # 结晶单质
        'liveness': _bar('livenessData'),    # 每日活跃度（日常）
        'bars': bars,                        # 全部数据条（今日数据页）
        'fetch_time': int(time.time()),
    }


def _signin_post(token: str, url: str, extra: dict[str, str]) -> dict[str, Any]:
    """签到相关接口公共封装（参数错误/风控/token 失效统一转 WuwaError）。"""
    try:
        resp = requests.post(url, headers=_headers(token), timeout=TIMEOUT,
                             data={'gameId': 3, **extra})
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException as exc:
        raise WuwaError(f'网络请求失败：{exc}') from exc
    except ValueError as exc:
        raise WuwaError(f'返回内容不是 JSON：{resp.text[:120]}') from exc
    code = payload.get('code')
    if code == 220:
        raise WuwaError('token 已失效，请重新登录该账号')
    return payload


def get_signin_info(token: str, role_id: str, server_id: str, user_id: str) -> dict[str, Any]:
    """查询签到状态 + 本月奖励配置（goodsId→名称映射）。

    返回 {signed: bool, goods: {goodsId: {'name','num','url'}}}。
    """
    payload = _signin_post(token, SIGNIN_INFO_URL,
                           {'serverId': server_id, 'roleId': role_id, 'userId': user_id})
    if payload.get('code') != 200:
        raise WuwaError(f'查询签到状态失败：{payload.get("msg") or payload.get("code")}')
    data = payload.get('data') if isinstance(payload.get('data'), dict) else {}
    goods: dict[str, dict[str, Any]] = {}
    for item in (data.get('signInGoodsConfigs') or []):
        if isinstance(item, dict) and item.get('goodsId') is not None:
            goods[str(item['goodsId'])] = {
                'name': str(item.get('goodsName') or '签到奖励'),
                'num': int(item.get('goodsNum') or 1),
                'url': str(item.get('goodsUrl') or ''),
            }
    return {'signed': bool(data.get('isSigIn')), 'goods': goods}


def read_signin_cache(token: str) -> dict[str, Any] | None:
    """读今日签到缓存 {signed, rewards}；无记录或记录非今天返回 None（视为未签）。"""
    with _CACHE_LOCK:
        cache = read_json(CACHE_FILE)
    entry = cache.get(_cache_key(token)) if isinstance(cache, dict) else None
    sign = entry.get('signin') if isinstance(entry, dict) else None
    if isinstance(sign, dict) and sign.get('date') == time.strftime('%Y-%m-%d'):
        return sign
    return None


def signin_state(token: str) -> bool:
    """今日是否已签（查看用，不发请求）。

    优先今日签到缓存（本应用签的才有记录）；无记录时若 widget 缓存是
    今天刷新过的，用其服务器态兜底（覆盖在手机 APP 签到的情况）。
    """
    sign = read_signin_cache(token)
    if sign and sign.get('signed'):
        return True
    entry = read_cache(token) or {}
    saved = entry.get('saved_at') or 0
    if saved and time.strftime('%Y-%m-%d', time.localtime(saved)) == time.strftime('%Y-%m-%d'):
        return bool((entry.get('data') or {}).get('sign_in'))
    return False


def write_signin_cache(token: str, signed: bool, rewards: list[str],
                       raw: dict[str, Any] | None = None) -> None:
    """记录今日签到结果（是否签到 + 获得的奖励明细），按天失效。

    合并写入保留 widget 数据，全程持锁防止并发覆盖丢记录——签到记录
    一旦丢失界面会显示未签，重复触发会再发签到请求。
    raw：signInV2 响应的原始 data（排障用，看服务器到底发了什么奖励）。
    """
    with _CACHE_LOCK:
        try:
            cache = read_json(CACHE_FILE)
            if not isinstance(cache, dict):
                cache = {}
            key = _cache_key(token)
            entry = cache.get(key) if isinstance(cache.get(key), dict) else {}
            entry['signin'] = {'date': time.strftime('%Y-%m-%d'),
                               'signed': signed, 'rewards': rewards}
            if raw is not None:
                entry['signin']['raw'] = raw
            cache[key] = entry
            CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False), encoding='utf-8')
        except (OSError, ValueError):
            pass  # 缓存写失败不影响签到本身


_CACHE_LOCK = threading.Lock()  # wuwa_cache.json 读-改-写互斥（并发覆盖会丢签到记录）
_SIGNING: set[str] = set()  # 签到进行中的 token（防连点/跨页重复触发真实请求）
_SIGNING_LOCK = threading.Lock()


def sign_in_auto(token: str) -> dict[str, Any]:
    """签到入口（UI 统一调）：自动从缓存取角色三件套，缺了先实时刷一次。

    防重入：同一 token 的签到进行中再次调用直接返回提示，不重复发请求。
    """
    if token in _SIGNING:
        return {'msg': '签到进行中，请勿重复点击', 'rewards': []}
    with _SIGNING_LOCK:
        _SIGNING.add(token)
    try:
        d = (read_cache(token) or {}).get('data') or {}
        rid, sid, uid = d.get('role_id'), d.get('server_id'), d.get('user_id')
        if not (rid and sid and uid):
            d = refresh_widget(token)
            rid, sid, uid = d['role_id'], d['server_id'], d['user_id']
        return sign_in(token, rid, sid, uid)
    finally:
        with _SIGNING_LOCK:
            _SIGNING.discard(token)


def sign_in(token: str, role_id: str, server_id: str, user_id: str) -> dict[str, Any]:
    """库街区游戏签到（/encourage/signIn/v2，库街区 APP「每日签到」同款）。

    今日已签（缓存或服务器确认）直接返回，不发多余请求；签到成功把
    奖励明细写进今日签到缓存。返回 {msg, rewards}。
    """
    if not token:
        raise WuwaError('未配置库街区 token')
    cached = read_signin_cache(token)
    if cached and cached.get('signed'):
        # 今日已签：返回缓存里的奖励明细，让 UI 也能展示「获得了什么」
        return {'msg': '今日已签到', 'rewards': list(cached.get('rewards') or []),
                'cached': True}

    info = get_signin_info(token, role_id, server_id, user_id)
    if info['signed']:
        write_signin_cache(token, True, [])
        return {'msg': '今日已签到', 'rewards': []}

    month = time.strftime('%m')
    payload = _signin_post(token, SIGNIN_URL,
                           {'serverId': server_id, 'roleId': role_id,
                            'userId': user_id, 'reqMonth': month})
    code = payload.get('code')
    if code == 1511:
        write_signin_cache(token, True, [])
        return {'msg': '今日已签到', 'rewards': []}
    if code not in (0, 200):
        raise WuwaError(f'签到失败：{payload.get("msg") or code}')

    result = payload.get('data') if isinstance(payload.get('data'), dict) else {}
    goods_map = info['goods']
    rewards = []
    for item in (result.get('todayList') or []):
        if not isinstance(item, dict) or item.get('goodsId') is None:
            continue
        meta = goods_map.get(str(item['goodsId'])) or {}
        name = str(meta.get('name') or '签到奖励')
        num = int(item.get('goodsNum') or meta.get('num') or 1)
        rewards.append(f'{name}×{num}')
    # 留存服务器原始返回：UI 显示的奖励若与游戏实际不符，用它排障
    write_signin_cache(token, True, rewards, raw=result)
    return {'msg': '签到成功', 'rewards': rewards}


_auto_refreshed: set[str] = set()


def auto_refresh_once() -> None:
    """本次应用运行期间自动刷新一次所有账号的缓存（启动时调用，静默执行）。

    只在缓存里没有任何该账号数据时才发请求，之后完全靠手动刷新按钮。
    """
    accs = get_accounts()

    def _fresh(token: str) -> bool:
        """缓存是今天刷新过的才算新鲜（隔夜缓存跨天后照样自动刷新）。"""
        saved = (read_cache(token) or {}).get('saved_at') or 0
        return bool(saved) and time.strftime(
            '%Y-%m-%d', time.localtime(saved)) == time.strftime('%Y-%m-%d')

    todo = [a['token'] for a in accs
            if a['token'] not in _auto_refreshed and not _fresh(a['token'])]
    for token in todo:
        _auto_refreshed.add(token)
    if not todo:
        return

    def _work() -> None:
        for token in todo:
            try:
                refresh_widget(token)
            except Exception:  # noqa: BLE001 - 静默：失败等用户手动刷新
                pass

    threading.Thread(target=_work, daemon=True).start()


# --------------------------------------------------------------------------- #
# 数据缓存：每次查询先读 wuwa_cache.json，点刷新才真正发请求并更新缓存
# --------------------------------------------------------------------------- #
CACHE_FILE = BASE_DIR / 'wuwa_cache.json'


def _cache_key(token: str) -> str:
    import hashlib  # noqa: PLC0415
    return hashlib.sha1(token.encode()).hexdigest()[:16]


def read_cache(token: str) -> dict[str, Any] | None:
    """读某账号的缓存数据（无/损坏返回 None）。"""
    with _CACHE_LOCK:
        cache = read_json(CACHE_FILE)
    entry = cache.get(_cache_key(token)) if isinstance(cache, dict) else None
    return entry if isinstance(entry, dict) and entry.get('data') else None


def write_cache(token: str, data: dict[str, Any]) -> None:
    """把一次成功的实时查询写进缓存文件（按 token 哈希分账号）。

    合并写入保留同条目下的签到记录，全程持锁——整条替换会把签到记录
    抹掉，导致界面显示未签、再次触发真实签到请求。
    """
    with _CACHE_LOCK:
        try:
            cache = read_json(CACHE_FILE)
            if not isinstance(cache, dict):
                cache = {}
            key = _cache_key(token)
            entry = cache.get(key) if isinstance(cache.get(key), dict) else {}
            entry['data'] = data
            entry['saved_at'] = int(time.time())
            cache[key] = entry
            CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False), encoding='utf-8')
        except (OSError, ValueError):
            pass  # 缓存写失败不影响主流程


def get_widget_cached(token: str) -> dict[str, Any] | None:
    """缓存优先查询：有缓存返回（标 cached=True），无缓存才发请求并写缓存。"""
    cached = read_cache(token)
    if cached:
        data = dict(cached['data'])
        data['cached'] = True
        data['cached_at'] = cached.get('saved_at') or 0
        return data
    data = fetch_widget(token)
    write_cache(token, data)
    return data


def refresh_widget(token: str) -> dict[str, Any]:
    """强制实时查询并更新缓存（刷新按钮）。返回数据带 cached_at 供倒计时重绘。"""
    data = fetch_widget(token)
    write_cache(token, data)
    data['cached'] = True
    data['cached_at'] = (read_cache(token) or {}).get('saved_at') or int(time.time())
    return data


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
