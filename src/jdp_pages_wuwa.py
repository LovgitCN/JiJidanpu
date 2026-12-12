"""集鸡蛋铺接单助手 · 鸣潮页：库街区多账号管理、每日签到、今日数据。

账号列表存 SETTINGS['wuwa_accounts']（[{name, token}]），wuwa_token 为当前账号；
首页「鸣潮今日」卡片显示当前账号的体力/活跃度，本页管理账号并展示全部九项数据。
"""

from __future__ import annotations

import threading
import time
from typing import Any

from nicegui import ui

from jdp_common import SETTINGS, save_settings
from jdp_notify import _fast_notify
from jdp_widgets import card_head, empty_state
from jdp_common import CLIPBOARD_JS
from jdp_wuwa_api import (
    WuwaError,
    get_accounts,
    get_widget_cached,
    read_cache,
    read_signin_cache,
    refresh_widget,
    remove_account,
    save_account,
    sign_in_auto,
    signin_state,
    switch_account,
)
from jdp_wuwa_login import open_login_dialog


def _fmt_full(ts: int, cur: int = 0, total: int = 0) -> str:
    """回满时间戳 → 「x小时y分后满」；已满/时间戳无效返回相应文案。"""
    if not ts:
        return ''
    if total and cur >= total:
        return ''  # 已回满无需文案
    left = ts - int(time.time())
    if left <= 0:
        return ''  # 时间戳已过期且未满（电台等无意义的 refresh）不显示
    h, m = left // 3600, (left % 3600) // 60
    return f'{h}小时{m:02d}分后更新' if h else f'{m}分钟后更新'


def render_wuwa(ctx: dict[str, Any]) -> None:
    state: dict[str, Any] = {
        'data': None,        # 当前账号 widget 数据
        'err': '',
        'snap': None,
        'signin': {},        # token → 签到状态文案（初始按登录态判定）
        'accounts': [],
        'auto_until': 0.0,   # 自动静默刷新防重入时间戳
    }

    def _acc_label(acc: dict[str, str], index: int) -> str:
        return acc['name'] or f'账号{index + 1}'

    # ------------------------------------------------------------------ #
    # 账号管理 + 每日签到：同一行左右两列并排
    # ------------------------------------------------------------------ #
    with ui.element('div').style('display:grid;grid-template-columns:repeat(2,minmax(0,1fr));'
                                 'gap:18px;align-items:start'):
        with ui.element('div').classes('card'):
            acc_head = ui.element('div').classes('card-head')
            with acc_head:
                acc_title = ui.element('div')
                with acc_title:
                    card_head('账号管理', 'manage_accounts', '0 个账号')
                ui.element('div').classes('spacer')
            acc_box = ui.element('div').classes('list')
        with ui.element('div').classes('card'):
            signin_head = ui.element('div').classes('card-head')
            with signin_head:
                signin_title = ui.element('div')
                with signin_title:
                    card_head('每日签到', 'task_alt', '库街区社区签到')
                ui.element('div').classes('spacer')
                ui.button('一键全部签到', icon='done_all', on_click=lambda: _sign_all()) \
                    .props('flat dense no-caps').classes('btn-ghost')
            signin_box = ui.element('div').classes('list')

    def _refresh_accounts() -> None:
        accs = get_accounts()
        state['accounts'] = accs
        acc_title.clear()
        with acc_title:
            card_head('账号管理', 'manage_accounts', f'{len(accs)} 个账号')
        acc_box.clear()
        with acc_box:
            if not accs:
                empty_state('还没有库街区账号，点右上角「添加账号」', 'person_add')
                return
            active = str(SETTINGS.get('wuwa_token') or '')
            for index, acc in enumerate(accs):
                is_active = acc['token'] == active
                with ui.element('div').classes('list-item'):
                    ui.icon('person' if is_active else 'person_outline') \
                        .style('font-size:18px;opacity:.8')
                    with ui.element('div').classes('list-main'):
                        with ui.row().classes('items-center') \
                                .style('gap:6px;flex-wrap:nowrap'):
                            ui.label(_acc_label(acc, index)).classes('list-title')
                            # 游戏特征码（= 角色 roleId，库街区角色卡片同号）
                            code = str(((read_cache(acc['token']) or {})
                                        .get('data') or {}).get('role_id') or '')
                            if code:
                                ui.label(f'特征码 {code}') \
                                    .style('font-size:11px;opacity:.6;'
                                           'white-space:nowrap')
                                _code_holder: dict[str, str] = {'code': code}

                                def _copy_code() -> None:
                                    ui.run_javascript(
                                        f'__jdpCopy({_code_holder["code"]!r})')
                                    _fast_notify('特征码已复制', type='positive')

                                ui.button(icon='content_copy', on_click=_copy_code) \
                                    .props('flat dense size=xs') \
                                    .classes('btn-ghost') \
                                    .tooltip('复制特征码')
                    if is_active:
                        ui.label('当前').classes('list-tag')
                        ui.button(icon='delete', on_click=lambda t=acc['token']: _delete(t)) \
                            .props('flat dense size=sm no-caps').classes('btn-ghost') \
                            .tooltip('删除账号')
                    else:
                        ui.button('切换', on_click=lambda t=acc['token']: _switch(t)) \
                            .props('flat dense no-caps').classes('btn-ghost')
                        ui.button(icon='delete', on_click=lambda t=acc['token']: _delete(t)) \
                            .props('flat dense size=sm no-caps').classes('btn-ghost') \
                            .tooltip('删除账号')

    def _switch(token: str) -> None:
        switch_account(token)
        state['data'], state['err'], state['snap'] = None, '', None
        _refresh_accounts()
        _refresh_signin_rows()
        _fetch_data()
        _fast_notify('已切换当前账号', type='info')

    def _delete(token: str) -> None:
        remove_account(token)
        state['data'], state['err'], state['snap'] = None, '', None
        state['signin'].pop(token, None)
        _refresh_accounts()
        _refresh_signin_rows()
        _fetch_data()
        _fast_notify('账号已删除', type='info')

    def _add_account() -> None:
        open_login_dialog(on_success=_on_login_success)

    def _on_login_success(token: str, name: str) -> None:
        """登录成功：保存账号并设为当前（会被调用两次补角色名，均幂等）。"""
        save_account(token, name)
        switch_account(token)
        state['data'], state['err'], state['snap'] = None, '', None
        _refresh_accounts()
        _refresh_signin_rows()
        _fetch_data()

    _add_btn = ui.button(icon='person_add', on_click=_add_account) \
        .props('flat dense no-caps size=sm').classes('btn-ghost')
    _add_btn.tooltip('添加账号（手机验证码登录）')
    _add_btn.move(acc_head)  # 挂到账号管理卡头部右上角
    _refresh_accounts()

    def _signin_label(token: str) -> str:
        return str(state['signin'].get(token) or '…')

    def _refresh_signin_rows() -> None:
        accs = get_accounts()
        signin_title.clear()
        with signin_title:
            signed = sum(1 for a in accs if state['signin'].get(a['token']) == '已签到')
            card_head('每日签到', 'task_alt',
                      f'{signed}/{len(accs)} 已签到' if accs else '暂无账号')
        signin_box.clear()
        with signin_box:
            if not accs:
                empty_state('添加账号后可一键签到', 'task_alt')
                return
            for index, acc in enumerate(accs):
                text = _signin_label(acc['token'])
                done = text.startswith('已签到')
                # 已签的行显示今日获得的奖励明细（读签到缓存）
                if done:
                    sign = read_signin_cache(acc['token'])
                    rewards = list((sign or {}).get('rewards') or [])
                    text = '已签到' + (' · ' + '、'.join(rewards[:3]) if rewards else '')
                with ui.element('div').classes('list-item'):
                    ui.icon('check_circle' if done else 'radio_button_unchecked') \
                        .style('font-size:18px;opacity:.8;'
                               + ('color:var(--pill-ok)' if done else ''))
                    with ui.element('div').classes('list-main'):
                        ui.label(_acc_label(acc, index)).classes('list-title')
                        ui.label(text).classes('list-sub')
                    ui.button('签到', on_click=lambda t=acc['token'], n=index: _sign_one(t, n)) \
                        .props('flat dense no-caps').classes('btn-ghost') \
                        .props('disabled' if done else '')

    # ------------------------------------------------------------------ #
    # 后台任务执行器：fn() 在线程里跑，结果由页面级常驻轮询 timer 在 UI 线程
    # 消费。绝不在点击回调里创建 ui.timer —— 点击回调的槽位绑在触发按钮上，
    # 按钮被列表重建删掉后再建元素会抛 "parent element deleted"。
    # ------------------------------------------------------------------ #
    pending: dict[str, dict[str, Any]] = {}

    def _bg_run(fn, done) -> None:  # noqa: ANN001 - 通用后台执行
        key = f'k{time.time()}_{id(fn)}'
        holder: dict[str, Any] = {'done': done}
        pending[key] = holder

        def _work() -> None:
            try:
                holder['ok'] = fn()
            except WuwaError as exc:
                holder['err'] = str(exc)
            except Exception as exc:  # noqa: BLE001
                holder['err'] = f'未知错误：{exc}'

        threading.Thread(target=_work, daemon=True).start()

    def _poll_pending() -> None:
        for key in list(pending):
            holder = pending[key]
            if 'ok' not in holder and 'err' not in holder:
                return  # 有任务未完成，等下一轮（串行消费避免重入）
            pending.pop(key)
            holder['done'](holder.get('ok'), str(holder.get('err') or ''))

    def _sign_one(token: str, index: int) -> None:
        state['signin'][token] = '签到中…'
        _refresh_signin_rows()

        def _apply(result: Any, err: str) -> None:
            accs = get_accounts()
            name = next((_acc_label(a, i) for i, a in enumerate(accs)
                         if a['token'] == token), '账号')
            if err:
                state['signin'][token] = f'失败：{err}'
                _fast_notify(f'{name} 签到失败：{err}', type='negative')
            else:
                res = result
                extra = ''
                if res['rewards']:
                    extra = ' ' + '、'.join(res['rewards'][:3])
                # 签到成功后文案以「已签到」开头（行内保留奖励明细，判定也用它）
                state['signin'][token] = '已签到' + extra if res['msg'] == '签到成功' \
                    else '已签到'
                _fast_notify(f'{name} {res["msg"]}{extra}', type='positive')
            # 签到状态变了 → 刷新该账号缓存；若是当前账号顺带刷新页面数据
            threading.Thread(
                target=lambda: refresh_widget(token), daemon=True).start()
            if token == str(SETTINGS.get('wuwa_token') or ''):
                state['data'], state['err'], state['snap'] = None, '', None
                _fetch_data(force=True)
            _refresh_signin_rows()

        def _do_sign() -> Any:
            # 角色三件套自动从缓存取（缺了先实时刷），签到结果写今日缓存
            return sign_in_auto(token)

        _bg_run(_do_sign, _apply)

    def _sign_all() -> None:
        accs = get_accounts()
        if not accs:
            _fast_notify('还没有账号，请先添加账号', type='warning')
            return
        for index, acc in enumerate(accs):
            if state['signin'].get(acc['token']) != '已签到':
                _sign_one(acc['token'], index)

    # ------------------------------------------------------------------ #
    # 今日数据卡（当前账号，九项数据两排网格 + 体力倒计时）
    # ------------------------------------------------------------------ #
    with ui.element('div').classes('card'):
        data_head = ui.element('div').classes('card-head')
        with data_head:
            data_title = ui.element('div')
            with data_title:
                card_head('今日数据', 'monitoring', '当前账号')
            ui.element('div').classes('spacer')
            # 刷新按钮带 30s 冷却（防连点）：冷却期点击弹剩余秒数提示
            refresh_state = {'until': 0.0}

            def _refresh_now() -> None:
                left = refresh_state['until'] - time.time()
                if left > 0:
                    _fast_notify(f'刷新太快啦，{int(left) + 1} 秒后再试', type='warning')
                    return
                refresh_state['until'] = time.time() + 30
                _fetch_all()

            def _cd_tick() -> None:
                left = refresh_state['until'] - time.time()
                if left > 0:
                    refresh_btn.disable()
                    refresh_tip.text = f'冷却中（{int(left) + 1}s）'
                else:
                    refresh_btn.enable()
                    refresh_tip.text = '刷新（更新缓存文件）'

            refresh_btn = ui.button(icon='refresh', on_click=_refresh_now) \
                .props('flat dense no-caps size=sm').classes('btn-ghost')
            # tooltip 只创建一次，冷却期改文本（重复 .tooltip() 会叠加气泡）
            refresh_tip = refresh_btn.tooltip('刷新（更新缓存文件）')
        data_box = ui.element('div').style(
            'display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;'
            'padding:10px 12px')

    def _apply_data(result: Any, err: str, token: str) -> None:
        """把一次今日数据查询结果回填到 UI（当前账号数据 + 签到行 + 账号命名）"""
        state['data'] = result
        state['err'] = err
        # 顺手更新签到状态（缓存优先 + 今日服务器态兜底）与未命名账号的角色名
        if result:
            for acc in get_accounts():
                if acc['token'] == token:
                    state['signin'].setdefault(
                        token, '已签到' if signin_state(token) else '未签到')
                    if not acc['name']:
                        save_account(token, result['role'])
                        _refresh_accounts()
            _refresh_signin_rows()
        _render_data()

    def _fetch_data(force: bool = False, silent: bool = False) -> None:
        token = str(SETTINGS.get('wuwa_token') or '')
        if not token:
            state['data'], state['err'] = None, ''
            _render_data()
            return

        # 缓存优先：force=False 先读缓存文件（没有才请求）；刷新按钮强制实时
        def _apply_wrap(result: Any, err: str) -> None:
            _apply_data(result, err, token)
            if force and not silent:  # 手动刷新给出结果反馈
                if err:
                    _fast_notify(f'刷新失败：{err}', type='negative')
                else:
                    _fast_notify('刷新完成', type='positive')

        _bg_run(lambda: refresh_widget(token) if force else get_widget_cached(token),
                _apply_wrap)

    def _fetch_all() -> None:
        """批量刷新：全部账号并行实时拉取，全部完成后一次性回 UI 更新。

        之前是「刷新当前账号 + 30s 冷却」，多账号要一轮轮等；现在点一次
        刷新所有账号同时发请求（互不等待），30s 冷却只防连点。
        当前账号的数据刷新后展示在今日数据卡里，其余账号只更新缓存。
        """
        accs = get_accounts()
        if not accs:
            _fast_notify('还没有账号，请先添加账号', type='warning')
            return
        results: dict[str, tuple[Any, str]] = {}
        _lock = threading.Lock()
        summary: dict[str, Any] = {}
        cur_token = str(SETTINGS.get('wuwa_token') or '')

        def _run() -> tuple[Any, str]:
            threads = []

            def _one(token: str) -> None:
                try:
                    d = refresh_widget(token)
                    with _lock:
                        results[token] = (d, '')
                except Exception as exc:  # noqa: BLE001 - 失败汇总到通知
                    with _lock:
                        results[token] = (None, str(exc))

            for acc in accs:
                t = threading.Thread(target=_one, args=(acc['token'],), daemon=True)
                t.start()
                threads.append(t)
            for t in threads:
                t.join()
            ok = sum(1 for d, e in results.values() if not e)
            summary['ok'] = ok
            summary['fails'] = [
                (acc.get('name') or f'账号{i + 1}')
                for i, acc in enumerate(accs)
                if (results.get(acc['token']) or (None, ''))[1]
            ]
            cur = cur_token
            data, err = results.get(cur, (None, ''))
            return data, err

        def _apply_all(result: Any, err: str) -> None:
            # 当前账号数据 + 签到行/账号名，与单账号刷新同一套更新逻辑
            _apply_data(result, err, cur_token)
            ok = int(summary.get('ok') or 0)
            fails = list(summary.get('fails') or [])
            if not fails:
                _fast_notify(f'已刷新全部 {ok} 个账号', type='positive')
            elif ok:
                _fast_notify(f'刷新完成：{ok} 成功，{len(fails)} 失败（{"、".join(fails)}）',
                             type='warning')
            else:
                _fast_notify(f'刷新失败：{"、".join(fails)}', type='negative')

        _bg_run(_run, _apply_all)

    def _render_data() -> None:
        data = state['data']
        err = state['err']
        snap = repr((data, err))
        if snap == state['snap']:
            return
        state['snap'] = snap
        data_title.clear()
        with data_title:
            if data:
                # 副标题：角色名 / 签到状态（缓存优先 + 今日服务器态兜底）
                signed = signin_state(str(SETTINGS.get('wuwa_token') or ''))
                card_head('今日数据', 'monitoring',
                          f'{data["role"]} · ' + ('已签到' if signed else '未签到'))
            elif err:
                card_head('今日数据', 'monitoring', err[:18])
            else:
                card_head('今日数据', 'monitoring', '未登录')
        data_box.clear()
        with data_box:
            token = str(SETTINGS.get('wuwa_token') or '')
            if not token and not data:
                empty_state('添加账号后显示体力/日常/深塔等全部数据', 'monitoring')
                return
            if err and not data:
                empty_state(err, 'error')
                return
            if not data:
                return
            for bar in data['bars']:
                ratio = min(bar['cur'] / bar['total'], 1.0) if bar['total'] else 0.0
                tail = _fmt_full(bar['refresh'], bar['cur'], bar['total']) \
                    if bar['refresh'] else ''
                with ui.element('div') \
                        .style('background:var(--soft);border-radius:10px;'
                               'padding:10px 12px'):
                    with ui.element('div').style('display:flex;align-items:baseline;'
                                                 'justify-content:space-between'):
                        ui.label(bar['name']).style(
                            'font-size:13px;font-weight:600;color:var(--item)')
                        # 无上限的项（如电台等级）只显示当前值
                        ui.label(str(bar['cur']) if not bar['total']
                                 else f'{bar["cur"]} / {bar["total"]}') \
                            .style('font-size:12px;opacity:.75')
                    if bar['total']:  # 无上限不画进度条
                        ui.linear_progress(value=ratio, show_value=False) \
                            .style('width:100%;height:6px;border-radius:4px;'
                                   'margin-top:7px;overflow:hidden')
                    if tail:
                        ui.label(tail).style('font-size:11px;opacity:.6;margin-top:5px')

    # 签到状态初始值：签到缓存优先，无记录时用今日 widget 服务器态兜底
    ui.run_javascript(CLIPBOARD_JS)  # 特征码复制用的剪贴板助手
    for _acc in get_accounts():
        state['signin'].setdefault(
            _acc['token'], '已签到' if signin_state(_acc['token']) else '未签到')
    _refresh_signin_rows()
    _fetch_data()

    def _redraw() -> None:
        """倒计时随时间推进；缓存超过 5 分钟自动静默刷新（体力会恢复）。"""
        data = state['data']
        if data and data.get('cached'):
            state['snap'] = None
            _render_data()
            cached_at = data.get('cached_at') or 0
            if time.time() - cached_at > 300 and state['auto_until'] < time.time():
                state['auto_until'] = time.time() + 300  # 防重入
                _fetch_data(force=True, silent=True)

    ui.timer(60, _redraw)
    ui.timer(1, _cd_tick)         # 刷新按钮 30s 冷却恢复
    ui.timer(0.5, _poll_pending)  # 常驻轮询：后台任务结果回 UI 线程（构建时创建）
