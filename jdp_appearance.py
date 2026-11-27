"""集鸡蛋铺接单助手 · 外观层：背景图路径/URL、外观 CSS/JS 生成、自绘标题栏拖动 JS。"""

from __future__ import annotations

from pathlib import Path

from jdp_common import BASE_DIR, SETTINGS
def background_path() -> Path | None:
    raw = str(SETTINGS.get('bg_image') or '').strip()
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path if path.is_file() else None


def background_url() -> str:
    path = background_path()
    if path is None:
        return ''
    try:
        version = int(path.stat().st_mtime)
    except OSError:
        version = 0
    return f'/_jdp/bg?v={version}'


def appearance_head() -> str:
    url = background_url()
    image = f'url("{url}")' if url else 'none'
    opacity = 1 if url else 0
    theme = str(SETTINGS.get('theme') or 'dark')
    return (
        '<style>:root{'
        f'--accent:{SETTINGS["accent"]};'
        f'--bg-image:{image};'
        f'--bg-opacity:{opacity};'
        f'--bg-dim:{SETTINGS["bg_dim"]};'
        f'--bg-blur:{int(SETTINGS["bg_blur"])}px;'
        f'--panel-alpha:{SETTINGS["panel_alpha"]};'
        '}</style>'
        f'<script>document.documentElement.dataset.theme = "{theme}";</script>'
    )


def appearance_js() -> str:
    url = background_url()
    theme = str(SETTINGS.get('theme') or 'dark')
    # 注意：值会被塞进 JS 双引号字符串里，url() 内必须用单引号，
    # 否则生成 'setProperty("--bg-image", "url("/_jdp/bg?v=x")")' —— 引号冲突导致
    # 整段 JS SyntaxError，上传背景后 CSS 变量一个都设不上（背景显示不出来）
    image = f"url('{url}')" if url else 'none'
    opacity = 1 if url else 0
    return (
        'const root = document.documentElement.style;'
        f'root.setProperty("--accent", "{SETTINGS["accent"]}");'
        f'root.setProperty("--bg-image", "{image}");'
        f'root.setProperty("--bg-opacity", "{opacity}");'
        f'root.setProperty("--bg-dim", "{SETTINGS["bg_dim"]}");'
        f'root.setProperty("--bg-blur", "{int(SETTINGS["bg_blur"])}px");'
        f'root.setProperty("--panel-alpha", "{SETTINGS["panel_alpha"]}");'
        f'document.documentElement.dataset.theme = "{theme}";'
        f'document.body.classList.toggle("body--dark", {str(theme != "light").lower()});'
        f'document.body.classList.toggle("body--light", {str(theme == "light").lower()});'
    )


def drag_support_js() -> str:
    """自绘标题栏的可靠拖动（替代 pywebview 内置拖动）。

    pywebview 内置实现把 mousemove/mouseup 挂在 window 上：鼠标快速拖动时
    光标会先于窗口移出 WebView，事件收不到 → 拖动冻住；mouseup 丢失后监听器
    残留还会导致窗口跟随光标漂移。这里改用 pointer capture（光标出窗事件
    不丢）+ 同样的「screenX - 初始clientX」自校正绝对定位公式，并在捕获阶段
    抢占 pywebview 的 body 级监听，避免两套拖动打架。
    """
    return """
(function() {
  if (window.__jdpDragInstalled) return;
  window.__jdpDragInstalled = true;
  var INTERACTIVE = 'button, .q-btn, input, textarea, .q-field, .nav-btn, a, .q-uploader, .game-launch, .game-switch';
  document.addEventListener('pointerdown', function(e) {
    if (e.button !== 0) return;
    var el = e.target.closest ? e.target.closest('.pywebview-drag-region') : null;
    if (!el) return;
    // 标题栏上的交互元素放行（点击导航/窗口按钮不应拖动窗口）
    if (e.target.closest(INTERACTIVE)) return;
    // 抢在 pywebview 的 body 冒泡监听之前拦截，防止其再挂一套拖动
    e.stopPropagation();
    if (!(window.pywebview && window.pywebview._jsApiCallback)) return;
    var initClientX = e.clientX, initClientY = e.clientY;
    var lastX = null, lastY = null;
    function onMove(ev) {
      // screenX - 初始clientX = 窗口应有的屏幕位置（自校正，见 pywebview 同款公式）
      var x = Math.round(ev.screenX - initClientX);
      var y = Math.round(ev.screenY - initClientY);
      if (x === lastX && y === lastY) return;
      lastX = x; lastY = y;
      try { window.pywebview._jsApiCallback('pywebviewMoveWindow', [x, y], 'move'); } catch (err) {}
    }
    function onUp() {
      document.removeEventListener('pointermove', onMove, true);
      document.removeEventListener('pointerup', onUp, true);
      document.removeEventListener('pointercancel', onUp, true);
    }
    try { el.setPointerCapture(e.pointerId); } catch (err) {}
    document.addEventListener('pointermove', onMove, true);
    document.addEventListener('pointerup', onUp, true);
    document.addEventListener('pointercancel', onUp, true);
  }, true);
})();
"""
