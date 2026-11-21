"""集鸡蛋铺接单助手 · 设置构建器：可复用的设置内容片段。

设置页已取消，所有设置都从标题栏账号胶囊的下拉菜单进入：
* build_background_settings() — 背景图片（预览 / 上传 / 本地选择 / 移除）
* build_visual_tweaks()       — 视觉微调（主题 / 暗化 / 模糊 / 面板透明 / 强调色）
* build_order_alerts()        — 订单提醒（大厅提醒 / 微信群监听，迷你卡片切换）
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from nicegui import app, ui

from jdp_appearance import appearance_js, background_url
from jdp_common import (
    ACCENTS,
    BASE_DIR,
    BG_DIR,
    HALL_GAMES,
    SETTINGS,
    save_settings,
)
from jdp_notify import _fast_notify, notify_existing_hall_matches
def build_background_settings() -> None:
    """背景图片设置（渲染到当前容器）：预览 / 上传 / 选择本地文件 / 移除。"""
    def refresh_visuals() -> None:
        ui.run_javascript(appearance_js())

    preview = ui.element('div').classes('bg-preview').style('margin-bottom:14px')
    url = background_url()
    if url:
        preview.style(f'background-image:url("{url}")')
    else:
        with preview:
            ui.label('未设置背景图片')

    def update_preview() -> None:
        preview.clear()
        current_url = background_url()
        preview.style('margin-bottom:14px')
        if current_url:
            preview.style(f'background-image:url("{current_url}")')
        else:
            preview.style('background-image:none')
            with preview:
                ui.label('未设置背景图片')

    async def on_upload(event) -> None:
        file = event.file
        suffix = Path(file.name).suffix.lower() or '.png'
        if suffix not in {'.jpg', '.jpeg', '.png', '.webp', '.bmp'}:
            _fast_notify('只支持图片文件（jpg / png / webp / bmp）', type='warning')
            return
        BG_DIR.mkdir(parents=True, exist_ok=True)
        target = BG_DIR / f'background_{int(time.time())}{suffix}'
        await file.save(target)
        SETTINGS['bg_image'] = str(target)
        save_settings()
        refresh_visuals()
        update_preview()
        _fast_notify('背景图片已更新', type='positive')

    async def pick_local_file() -> None:
        window = app.native.main_window
        if window is None:
            _fast_notify('浏览器预览模式请用「上传图片」', type='info')
            return
        try:
            import webview
            dialog_type = int(getattr(webview.FileDialog, 'OPEN', 10))
        except Exception:  # noqa: BLE001
            dialog_type = 10
        try:
            selected = await window.create_file_dialog(
                dialog_type,
                directory=str(BASE_DIR),
                file_types=('图片文件 (*.jpg;*.jpeg;*.png;*.webp;*.bmp)', '所有文件 (*.*)'),
            )
        except Exception as exc:  # noqa: BLE001
            _fast_notify(f'打开文件选择器失败：{exc}', type='negative')
            return
        if not selected:
            return
        SETTINGS['bg_image'] = str(selected[0])
        save_settings()
        refresh_visuals()
        update_preview()
        _fast_notify('背景图片已更新', type='positive')

    def clear_background() -> None:
        SETTINGS['bg_image'] = ''
        save_settings()
        refresh_visuals()
        update_preview()
        _fast_notify('已恢复默认深色背景', type='info')

    with ui.element('div').classes('toolbar'):
        uploader = ui.upload(auto_upload=True, on_upload=on_upload,
                             max_file_size=30_000_000)
        uploader.props('accept="image/*"').classes('hidden-uploader')
        ui.button('上传图片', icon='upload',
                  on_click=lambda: ui.run_javascript(
                      "document.querySelector('.hidden-uploader input[type=file]')?.click()"
                  )).classes('btn-ghost')
        ui.button('选择本地文件', icon='folder_open',
                  on_click=pick_local_file).classes('btn-ghost')
        ui.button('移除背景', icon='delete_outline',
                  on_click=clear_background).classes('btn-ghost')
def build_visual_tweaks() -> None:
    """视觉微调控件（渲染到当前容器）：主题 / 背景暗化 / 图片模糊 / 面板不透明 / 强调色。"""
    def refresh_visuals() -> None:
        ui.run_javascript(appearance_js())

    def set_option(key: str, value: Any) -> None:
        SETTINGS[key] = value
        save_settings()
        refresh_visuals()

    # ---------- 主题：黑色 / 白色 ----------
    ui.label('主题').classes('kv-key').style('display:block;margin-bottom:8px')
    theme_btns: dict[str, Any] = {}

    def set_theme(mode: str) -> None:
        set_option('theme', mode)
        for name, element in theme_btns.items():
            element.classes(replace='seg-btn active' if name == mode else 'seg-btn')

    with ui.element('div').classes('segmented').style('margin-bottom:14px'):
        dark_btn = ui.element('div').classes(
            'seg-btn active' if SETTINGS['theme'] == 'dark' else 'seg-btn')
        with dark_btn:
            ui.icon('dark_mode').style('font-size:15px').style('margin-right:5px')
            ui.label('黑色')
        dark_btn.on('click', lambda: set_theme('dark'))
        theme_btns['dark'] = dark_btn

        light_btn = ui.element('div').classes(
            'seg-btn active' if SETTINGS['theme'] == 'light' else 'seg-btn')
        with light_btn:
            ui.icon('light_mode').style('font-size:15px').style('margin-right:5px')
            ui.label('白色')
        light_btn.on('click', lambda: set_theme('light'))
        theme_btns['light'] = light_btn

    with ui.element('div').classes('range-row'):
        ui.label('背景暗化').classes('kv-key')
        ui.slider(min=0, max=0.95, step=0.05, value=SETTINGS['bg_dim'],
                  on_change=lambda e: (dim_label.set_text(f'{int(e.value * 100)}%'),
                                       set_option('bg_dim', round(e.value, 2)))
                  ).props('color=primary').classes('w-52')
        dim_label = ui.label(f'{int(SETTINGS["bg_dim"] * 100)}%').classes('range-val')

    with ui.element('div').classes('range-row'):
        ui.label('图片模糊').classes('kv-key')
        ui.slider(min=0, max=24, step=1, value=SETTINGS['bg_blur'],
                  on_change=lambda e: (blur_label.set_text(f'{int(e.value)} px'),
                                       set_option('bg_blur', int(e.value)))
                  ).props('color=primary').classes('w-52')
        blur_label = ui.label(f'{int(SETTINGS["bg_blur"])} px').classes('range-val')

    with ui.element('div').classes('range-row'):
        ui.label('面板不透明').classes('kv-key')
        ui.slider(min=0.10, max=0.98, step=0.01, value=SETTINGS['panel_alpha'],
                  on_change=lambda e: (alpha_label.set_text(f'{int(e.value * 100)}%'),
                                       set_option('panel_alpha', round(e.value, 2)))
                  ).props('color=primary').classes('w-52')
        alpha_label = ui.label(f'{int(SETTINGS["panel_alpha"] * 100)}%').classes('range-val')

    ui.element('div').classes('divider')
    ui.label('强调色').classes('kv-key').style('display:block;margin-bottom:10px')
    swatches: dict[str, Any] = {}

    def set_accent(color: str) -> None:
        SETTINGS['accent'] = color
        save_settings()
        refresh_visuals()
        for name, element in swatches.items():
            element.classes(replace='swatch active' if name == color else 'swatch')

    with ui.element('div').classes('swatches'):
        for color, _label in ACCENTS:
            element = ui.element('div').classes(
                'swatch active' if color == SETTINGS['accent'] else 'swatch'
            ).style(f'background:{color}')
            element.on('click', lambda c=color: set_accent(c))
            swatches[color] = element
def build_order_alerts() -> None:
    """订单提醒配置（渲染到当前容器）：迷你卡片切换「大厅提醒 / 微信群监听」。

    两个面板的启动开关都在首页对应卡片右上角，这里只负责过滤条件配置。
    """
    active_tab = {'key': 'hall'}
    panels: dict[str, Any] = {}
    tiles: dict[str, Any] = {}

    def _show_tab(key: str) -> None:
        active_tab['key'] = key
        for name, panel in panels.items():
            panel.style('display:block' if name == key else 'display:none')
        for name, tile in tiles.items():
            tile.classes(replace='mini-card active' if name == key else 'mini-card')

    with ui.element('div').classes('mini-card-row'):
        for key, _icon, _label in (('hall', 'local_fire_department', '大厅提醒'),
                                   ('wx', 'forum', '微信群监听')):
            tiles[key] = ui.element('div').classes(
                'mini-card active' if key == active_tab['key'] else 'mini-card')
            with tiles[key]:
                ui.icon(_icon).classes('mini-card-icon')
                ui.label(_label)
            tiles[key].on('click', lambda k=key: _show_tab(k))

    panels['hall'] = ui.element('div')
    with panels['hall']:
        _SAVED_TIP = '已保存，命中全部已设条件的大厅新订单才会弹窗'
        # 文本框防抖：输入过程中只更新内存，停手 3 秒后才写盘+提示；
        # 失焦（点别处）立即保存。避免逐键弹通知，也避免停顿被打断。
        hall_debounce = {'last': 0.0}

        def _save_hall_now() -> None:
            hall_debounce['last'] = 0.0
            save_settings()
            _fast_notify(_SAVED_TIP, type='positive')
            notify_existing_hall_matches()  # 保存后立即检查大厅现存匹配订单

        def _flush_hall_later() -> None:
            if hall_debounce['last'] and time.time() - hall_debounce['last'] >= 3.0:
                _save_hall_now()

        ui.timer(0.5, _flush_hall_later)

        def _on_blur() -> None:
            if hall_debounce['last']:
                _save_hall_now()

        def on_games_change(event) -> None:
            SETTINGS['hall_games'] = [str(v) for v in (event.value or [])]
            save_settings()
            _fast_notify(_SAVED_TIP, type='positive')
            notify_existing_hall_matches()  # 保存后立即检查大厅现存匹配订单

        def on_keywords_change(event) -> None:
            SETTINGS['hall_keywords'] = str(event.value or '').strip()
            hall_debounce['last'] = time.time()  # 停手 3 秒或失焦后统一保存

        def on_price_change(event) -> None:
            raw = str(event.value or '').strip()
            if raw:
                try:
                    float(raw)
                except ValueError:
                    SETTINGS['hall_min_price'] = ''
                    save_settings()
                    _fast_notify('价格格式不正确，已忽略（只填数字）', type='warning')
                    return
            SETTINGS['hall_min_price'] = raw
            hall_debounce['last'] = time.time()  # 停手 3 秒或失焦后统一保存

        ui.label('提醒游戏（不选 = 不限游戏）').classes('field-label').style('margin-top:4px')
        ui.select(
            HALL_GAMES,
            multiple=True,
            value=list(SETTINGS.get('hall_games') or []),
            on_change=on_games_change,
        ).classes('w-full').props('outlined dense use-chips hide-bottom-space')

        with ui.element('div').classes('form-cols').style('margin-top:12px'):
            with ui.element('div').classes('form-col'):
                ui.label('项目内容关键字（可选，多个用逗号分隔）').classes('field-label')
                kw_input = ui.input(
                    value=str(SETTINGS.get('hall_keywords') or ''),
                    on_change=on_keywords_change,
                ).classes('w-full').props('outlined dense hide-bottom-space')
            with ui.element('div').classes('form-col form-col-price'):
                ui.label('最低价格 ¥（可选）').classes('field-label')
                price_input = ui.input(
                    value=str(SETTINGS.get('hall_min_price') or ''),
                    on_change=on_price_change,
                ).classes('w-full').props('outlined dense type=number hide-bottom-space')
        kw_input.on('blur', _on_blur)
        price_input.on('blur', _on_blur)

        with ui.element('div').classes('tip').style('margin-top:8px'):
            ui.icon('info').style('font-size:16px;margin-top:2px')
            ui.label('三项条件都不填 = 不弹任何提醒；设置任意几项后，新订单需同时满足'
                     '已设条件（游戏、内容关键字、价格不低于设定值）才会弹窗。'
                     '关键字支持逗号 / 分号 / 空格分隔。')

    panels['wx'] = ui.element('div').style('display:none')
    with panels['wx']:
        from jdp_wechat import WATCH_STATE  # noqa: PLC0415 - 状态展示

        with ui.element('div').classes('kv'):
            ui.label('监听状态').classes('kv-key')
            # 监听状态实时刷新（后台线程持续更新 WATCH_STATE，这里 2 秒同步一次显示）
            wx_status_label = ui.label(
                f'{WATCH_STATE["status"]} {WATCH_STATE["detail"]}'.strip()).classes('kv-val')

        def _refresh_wx_status() -> None:
            try:
                wx_status_label.set_text(
                    f'{WATCH_STATE["status"]} {WATCH_STATE["detail"]}'.strip())
            except Exception:  # noqa: BLE001 - 页面已切走时静默
                pass

        ui.timer(2.0, _refresh_wx_status)

        _WX_SAVED_TIP = '已保存，微信监听条件实时生效'
        # 与大厅提醒同款防抖：输入中只更新内存，停手 3 秒或失焦后写盘+提示，
        # 避免逐键写盘和通知刷屏
        wx_debounce = {'last': 0.0}

        def _save_wx_now() -> None:
            wx_debounce['last'] = 0.0
            save_settings()
            _fast_notify(_WX_SAVED_TIP, type='positive')

        def _flush_wx_later() -> None:
            if wx_debounce['last'] and time.time() - wx_debounce['last'] >= 3.0:
                _save_wx_now()

        ui.timer(0.5, _flush_wx_later)

        def _on_wx_blur() -> None:
            if wx_debounce['last']:
                _save_wx_now()

        def _save_wx(key: str, event, numeric: bool = False) -> None:
            raw = str(event.value or '').strip()
            if numeric and raw:
                try:
                    float(raw)
                except ValueError:
                    SETTINGS[key] = ''
                    save_settings()
                    _fast_notify('价格格式不正确，已忽略（只填数字）', type='warning')
                    return
            SETTINGS[key] = raw
            wx_debounce['last'] = time.time()  # 停手 3 秒或失焦后统一保存

        ui.label('群名关键字（填群聊窗口标题里的一部分）').classes('field-label').style('margin-top:4px')
        wx_group_input = ui.input(
            value=str(SETTINGS.get('wx_group') or ''),
            on_change=lambda e: _save_wx('wx_group', e),
        ).classes('w-full').props('outlined dense hide-bottom-space')

        with ui.element('div').classes('form-cols').style('margin-top:12px'):
            with ui.element('div').classes('form-col'):
                ui.label('消息关键字（可选，多个用逗号分隔）').classes('field-label')
                wx_kw_input = ui.input(
                    value=str(SETTINGS.get('wx_keywords') or ''),
                    on_change=lambda e: _save_wx('wx_keywords', e),
                ).classes('w-full').props('outlined dense hide-bottom-space')
            with ui.element('div').classes('form-col form-col-price'):
                ui.label('最低价格 ¥（可选）').classes('field-label')
                wx_price_input = ui.input(
                    value=str(SETTINGS.get('wx_min_price') or ''),
                    on_change=lambda e: _save_wx('wx_min_price', e, numeric=True),
                ).classes('w-full').props('outlined dense type=number hide-bottom-space')
        wx_group_input.on('blur', _on_wx_blur)
        wx_kw_input.on('blur', _on_wx_blur)
        wx_price_input.on('blur', _on_wx_blur)

        with ui.element('div').classes('tip').style('margin-top:8px'):
            ui.icon('info').style('font-size:16px;margin-top:2px')
            ui.label('用法：微信里右键目标群 → 打开独立聊天窗口（被遮挡可以，'
                     '最小化不行）。群名关键字和过滤条件在这里配置好，'
                     '到首页「微信监听日志」卡片打开「监听」开关即可。'
                     '后台每 1 秒截图一次，画面无变化时跳过识别（几乎不占 CPU），'
                     '新消息需同时满足已设条件才会弹系统通知。监听状态每 2 秒自动刷新。')
