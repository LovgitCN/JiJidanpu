"""集鸡蛋铺接单助手 · 全局样式：整套应用 CSS 字符串（自 Jidanpu_UI.py 原样迁移）。"""

CSS = """
:root {
  --accent: #5b8cff;
  --accent-2: #7c5cff;
  --bg-image: none;
  --bg-opacity: 0;
  --bg-dim: 0.38;
  --bg-blur: 0px;
  --panel-alpha: 0.35;
  --radius: 16px;
  /* ---- 主题语义变量（黑色主题默认值，组件样式只引用这些变量） ---- */
  --page: #080a0f;
  --grad-1: #0b0e15;
  --veil-rgb: 6, 8, 12;
  --panel-rgb: 17, 21, 30;
  --soft: rgba(255, 255, 255, 0.04);
  --soft-strong: rgba(255, 255, 255, 0.065);
  --stripe: rgba(255, 255, 255, 0.015);
  --text: #e7ecf5;
  --text-strong: #ffffff;
  --text-2: #b9c3d4;
  --text-3: #9aa6bd;
  --muted: #8b96ab;
  --item: #dbe2ee;
  --line: rgba(255, 255, 255, 0.07);
  --scrollbar: rgba(255, 255, 255, 0.14);
  --scrollbar-hover: rgba(255, 255, 255, 0.26);
  --menu-bg: #141a24;
  --log-bg: #0d1118;
  --notify-bg: #171e2a;
  --img-tile: rgba(0, 0, 0, 0.25);
  --pill-ok: #6ee7b7;
  --pill-warn: #fcd34d;
  --pill-info: #93c5fd;
  --pill-hot: #ff8a65;
  --pill-danger: #f87171;
  --menu-active: #8fb0ff;   /* 下拉菜单选中项/聚焦标签：深色背景配浅强调色 */
  color-scheme: dark;       /* 原生控件（输入框/滚动条/自动填充）跟随深色主题 */
}

/* 白色主题：只切换语义变量取值，所有组件样式自动跟随 */
html[data-theme="light"] {
  --page: #eef1f7;
  --grad-1: #f8fafd;
  --veil-rgb: 248, 250, 253;
  --panel-rgb: 255, 255, 255;
  --soft: rgba(15, 23, 42, 0.045);
  --soft-strong: rgba(15, 23, 42, 0.085);
  --stripe: rgba(15, 23, 42, 0.025);
  --text: #1c2536;
  --text-strong: #0d1526;
  --text-2: #3d4c66;
  --text-3: #5a6b88;
  --muted: #74839e;
  --item: #26324a;
  --line: rgba(15, 23, 42, 0.10);
  --scrollbar: rgba(15, 23, 42, 0.22);
  --scrollbar-hover: rgba(15, 23, 42, 0.35);
  --menu-bg: #ffffff;
  --log-bg: #f4f6fb;
  --notify-bg: #ffffff;
  --img-tile: rgba(15, 23, 42, 0.08);
  --pill-ok: #0c8a5f;
  --pill-warn: #b45309;
  --pill-info: #1d6fd8;
  --pill-hot: #d9480f;
  --pill-danger: #d13438;
  --menu-active: #1d5fd6;   /* 白底需要更深的强调色，浅蓝会看不清 */
  color-scheme: light;      /* 原生控件跟随浅色主题 */
}

html, body { height: 100%; margin: 0; }
body {
  background-color: var(--page);
  background-image:
    radial-gradient(1100px 540px at 6% -14%, color-mix(in srgb, var(--accent) 26%, transparent), transparent 62%),
    radial-gradient(900px 500px at 104% -6%, color-mix(in srgb, var(--accent-2) 20%, transparent), transparent 58%),
    linear-gradient(180deg, var(--grad-1) 0%, var(--page) 100%);
  /* 注意：不要加 background-attachment:fixed —— body 本身不滚动（overflow:hidden），
     fixed 毫无作用，却是 WebView2 最小化恢复后背景错位/拉伸的经典 bug 源 */
  color: var(--text);
  font-family: "Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI", "PingFang SC", system-ui, sans-serif;
  overflow: hidden;
  -webkit-font-smoothing: antialiased;
}

body::before {
  content: "";
  position: fixed;
  /* inset 负值足够大即可盖住 blur 边缘渗色，不用 transform:scale ——
     fixed + transform 的合成层在最小化恢复后经常渲染错乱 */
  inset: -24px;
  z-index: -2;
  background-image: var(--bg-image);
  background-size: cover;
  background-position: center;
  filter: blur(var(--bg-blur));
  opacity: var(--bg-opacity, 0);
  transition: opacity 0.4s ease, filter 0.3s ease;
}
body::after {
  content: "";
  position: fixed;
  inset: 0;
  z-index: -1;
  background: rgba(var(--veil-rgb), var(--bg-dim, 0.38));
  opacity: var(--bg-opacity, 0);
  transition: opacity 0.4s ease, background 0.3s ease;
}

/* NiceGUI / Quasar 默认布局重置 */
.nicegui-content, .q-page, .q-page-container { padding: 0 !important; }
.nicegui-content { gap: 0 !important; display: flex !important; flex-direction: column; min-height: 100vh; }
.q-layout, .q-drawer__content { background: transparent !important; }

::-webkit-scrollbar { width: 10px; height: 10px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb {
  background: var(--scrollbar);
  border-radius: 8px;
  border: 2px solid transparent;
  background-clip: content-box;
}
::-webkit-scrollbar-thumb:hover { background: var(--scrollbar-hover); background-clip: content-box; }

/* ---------------- 骨架 ---------------- */
.app-shell { display: flex; flex-direction: column; height: 100vh; width: 100%; overflow: hidden; }

.app-titlebar {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 16px;
  height: 62px;
  padding: 0 14px 0 14px;  /* 去掉左侧 brand 的 20px 缩进，两边对称 */
  background: transparent;  /* 标题栏透明，直接透出 body 背景图 */
  user-select: none;
  position: relative;  /* 让 titlebar-right-tools 的绝对定位锚在此处 */
}

/* 导航真正水平居中：撑满剩余空间 + 内部 justify-content:center */
.titlebar-nav-center {
  flex: 1 1 auto;
  justify-content: center;
  padding: 0 120px;  /* 给右侧工具条预留空间，防止小窗口时重叠 */
}

/* 右侧工具条绝对定位，不参与 flex 流，nav 就不会被挤偏 */
.titlebar-right-tools {
  position: absolute;
  right: 10px;
  top: 50%;
  transform: translateY(-50%);
  display: flex;
  align-items: center;
  gap: 10px;
}

.nav { display: flex; align-items: center; gap: 4px; }
.nav-btn {
  display: flex; align-items: center; gap: 7px;
  height: 36px; padding: 0 15px; border-radius: 10px;
  font-size: 13.5px; color: var(--text-3); cursor: pointer;
  border: 1px solid transparent;
  transition: background 0.18s ease, color 0.18s ease, border-color 0.18s ease;
}
.nav-btn:hover { background: var(--soft-strong); color: var(--text); }
.nav-btn.active {
  color: var(--text-strong);
  background: linear-gradient(180deg, color-mix(in srgb, var(--accent) 30%, transparent), color-mix(in srgb, var(--accent) 12%, transparent));
  border-color: color-mix(in srgb, var(--accent) 46%, transparent);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.08);
}
.nav-btn .q-icon { font-size: 17px; }
/* 导航栏游戏启动按钮：常态强调色，游戏中转绿色 */
/* ---- 左上角游戏盒：启动游戏（图标+文字） + 服务器切换（纯图标）同盒 ---- */
.game-box {
  flex: 0 0 auto;
  display: flex; align-items: stretch; height: 46px;
  border-radius: 14px; overflow: hidden;
  background: var(--soft); border: 1px solid var(--line);
}
.game-launch {
  display: flex; align-items: center; gap: 8px; padding: 0 12px;
  font-size: 14px; color: var(--accent); cursor: pointer;
  transition: background 0.18s ease;
}
.game-launch:hover { background: var(--soft-strong); }
.game-launch .game-icon { font-size: 24px; color: var(--accent); }
.game-launch .game-icon.running { color: #34d399; }
.game-sep { width: 1px; margin: 9px 0; background: var(--line); }
.game-switch {
  display: flex; align-items: center; padding: 0 10px;
  color: var(--text-3); cursor: pointer;
  transition: background 0.18s ease, color 0.18s ease;
}
.game-switch:hover { background: var(--soft-strong); color: var(--accent); }
.game-switch .q-icon { font-size: 20px; }

.spacer { flex: 1 1 auto; }

.chip {
  display: flex; align-items: center; gap: 8px;
  height: 30px; padding: 0 12px; border-radius: 999px;
  font-size: 12px; color: var(--text-2);
  background: var(--soft);
  border: 1px solid var(--line);
}
.chip .dot { width: 7px; height: 7px; border-radius: 50%; background: #34d399; box-shadow: 0 0 10px #34d399; }
.chip .dot.off { background: #fbbf24; box-shadow: 0 0 10px #fbbf24; }

.btn-primary.q-btn {
  text-transform: none; font-weight: 600; font-size: 13px;
  color: #fff; border-radius: 10px; padding: 6px 16px; min-height: 34px;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow: 0 10px 24px -12px color-mix(in srgb, var(--accent) 90%, transparent);
}
.btn-primary.q-btn:hover { filter: brightness(1.08); }
.btn-primary.q-btn .q-icon { font-size: 18px; }

.btn-ghost.q-btn {
  text-transform: none; font-weight: 500; font-size: 13px;
  color: var(--text-2); border-radius: 10px; padding: 6px 14px; min-height: 34px;
  background: var(--soft);
  border: 1px solid var(--line);
}
.btn-ghost.q-btn:hover { background: var(--soft-strong); color: var(--text-strong); }
.btn-ghost.q-btn .q-icon { font-size: 17px; }

/* 分页器：紧凑页码按钮（无边框，悬停浅底，当前页渐变高亮） */
.pager {
  display: flex; align-items: center; justify-content: center;
  gap: 2px; padding-top: 8px; width: 100%;
}
.pager-btn {
  display: flex; align-items: center; justify-content: center;
  min-width: 27px; height: 27px; padding: 0 6px;
  border-radius: 8px; cursor: pointer; user-select: none;
  font-size: 12.5px; font-weight: 500; font-variant-numeric: tabular-nums;
  color: var(--text-3);
  transition: background 0.15s ease, color 0.15s ease;
}
.pager-btn:hover { background: var(--soft-strong); color: var(--text-strong); }
.pager-btn .q-icon { font-size: 16px; }
.pager-btn.pager-active {
  color: #fff; font-weight: 600;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow: 0 6px 14px -9px color-mix(in srgb, var(--accent) 90%, transparent);
}
.pager-btn.pager-active:hover { color: #fff; filter: brightness(1.08); }
.pager-btn.pager-disabled { opacity: 0.28; cursor: default; pointer-events: none; }
.pager-gap { color: var(--muted); font-size: 12px; padding: 0 2px; user-select: none; }

.win-controls { display: flex; align-items: center; gap: 2px; margin-left: 6px; }
.win-btn.q-btn { min-height: 30px; min-width: 40px; padding: 0; border-radius: 8px; color: var(--muted); }
.win-btn.q-btn .q-icon { font-size: 17px; }
.win-btn.q-btn:hover { background: var(--soft-strong); color: var(--text-strong); }
.win-btn.close.q-btn:hover { background: #e81123; color: #fff; }

/* ---------------- 内容区 ---------------- */
.app-content { flex: 1 1 auto; overflow-y: auto; overflow-x: hidden; padding: 22px 24px 30px; transition: opacity .45s ease; }
.container { max-width: 1280px; margin: 0 auto; display: flex; flex-direction: column; gap: 18px; width: 100%; }

/* 纯享模式：内容区几乎隐去，背景图成为主角；标题栏保留（导航变淡但仍可点击，方便退出） */
.app-shell.zen-mode .app-content { opacity: 0.05; pointer-events: none; }
.app-shell.zen-mode .titlebar-nav-center { opacity: 0.25; }
.titlebar-nav-center { transition: opacity .45s ease; }

/* 卡片头部的常驻迷你开关（首页大厅「提醒」/ 监听日志「监听」） */
.head-switch { font-size: 11.5px; }
.head-switch .q-toggle__label { font-size: 11.5px; color: var(--muted); padding-right: 2px; }

/* 标题栏账号胶囊下拉（我的 / 纯享模式） */
.chip-btn { background: transparent !important; padding: 3px 6px !important; border-radius: 9px; }
.chip-btn:hover { background: var(--soft-strong) !important; }
.menu-state { margin-left: auto; padding-left: 18px; font-size: 11.5px; color: var(--muted); }
/* 下拉菜单项：图标与文字垂直居中对齐，右侧状态字与主体文字分离 */
.title-menu { min-width: 150px; padding: 5px 0; }
.title-menu .q-item { min-height: 34px; padding: 5px 14px; font-size: 12.5px; align-items: center; }
.title-menu .q-item__section--side { min-width: 0; padding: 0; margin: 0; }
.title-menu-icon { font-size: 17px !important; margin-right: 9px; flex: none; }
/* 下拉菜单顶部的当前用户行（静态展示，不可点击） */
.menu-header { display: flex; align-items: center; padding: 8px 14px 6px; font-size: 12.5px; font-weight: 600; color: var(--item); }

.card {
  position: relative;
  background: rgba(var(--panel-rgb), var(--panel-alpha));
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 16px 18px;
  backdrop-filter: blur(18px) saturate(130%);
  box-shadow: 0 24px 50px -32px rgba(0, 0, 0, 0.55), inset 0 1px 0 rgba(255, 255, 255, 0.04);
}

.card-head { display: flex; align-items: center; gap: 10px; margin-bottom: 14px; }
.card-icon {
  width: 30px; height: 30px; border-radius: 9px; font-size: 17px;
  display: flex; align-items: center; justify-content: center;
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 16%, transparent);
}
.card-title { font-size: 13.5px; font-weight: 620; letter-spacing: 0.3px; }
.muted { color: var(--muted); font-size: 12.5px; }
.img-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin-top: 8px; }
.img-grid .nicegui-image { border-radius: 10px; overflow: hidden; border: 1px solid var(--line); background: var(--img-tile); transition: border-color .15s; }
.img-grid .nicegui-image:hover { border-color: var(--accent); }
.img-grid .q-img { height: 120px; }
.img-grid .q-img > div:first-child { padding-bottom: 0 !important; }
.img-grid img { display: block; width: 100%; height: 120px; object-fit: cover; object-position: top; }
.img-grid > div > .q-checkbox, .img-grid > div > .q-btn { opacity: 0; transition: opacity .15s; }
.img-grid > div:hover > .q-checkbox, .img-grid > div:hover > .q-btn { opacity: 1; }
.img-name {
  margin-top: 5px; font-size: 11px; color: var(--muted); text-align: center;
  max-width: 128px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
/* 图片文件弹窗的分类页签 */
.jdp-tabs { background: transparent; border-bottom: 1px solid var(--line); }
.jdp-tabs .q-tab { color: var(--muted); min-height: 40px; padding: 0 14px; }
.jdp-tabs .q-tab--active { color: var(--accent); }
.jdp-tabs .q-tab--active .q-tab__label { font-weight: 600; }
.jdp-tabs .q-tab__indicator { background: var(--accent); }
.jdp-tab-panels { background: transparent; }
.jdp-tab-panels .q-tab-panel { padding: 10px 0 0; align-items: stretch; }  /* 覆盖 NiceGUI 的 flex-start，网格占满整行 */
.card-hint { font-size: 11.5px; color: var(--muted); }

.grid-4 { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 16px; }
.grid-main { display: grid; grid-template-columns: minmax(0, 1.65fr) minmax(0, 1fr); gap: 18px; }
.grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; align-items: start; }
.stack { display: flex; flex-direction: column; gap: 18px; }

@media (max-width: 1180px) {
  .grid-4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .grid-main { grid-template-columns: minmax(0, 1fr); }
  .grid-2 { grid-template-columns: minmax(0, 1fr); }
}

/* ---------------- 统计卡 ---------------- */
.stat-card { display: flex; align-items: center; gap: 14px; padding: 16px; overflow: hidden; }
.stat-card::after {
  content: ""; position: absolute; right: -30px; top: -40px; width: 120px; height: 120px;
  border-radius: 50%; background: color-mix(in srgb, var(--accent) 16%, transparent);
  filter: blur(20px); pointer-events: none;
}
.stat-icon {
  width: 42px; height: 42px; border-radius: 13px; flex: 0 0 auto;
  display: flex; align-items: center; justify-content: center; font-size: 21px;
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 15%, transparent);
  border: 1px solid color-mix(in srgb, var(--accent) 24%, transparent);
}
.stat-body { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.stat-value { font-size: 23px; font-weight: 700; letter-spacing: 0.3px; line-height: 1.1; }
.stat-label { font-size: 12px; color: var(--text-3); }
.stat-hint { font-size: 11px; color: var(--muted); }
.tone-green .stat-icon { color: #34d399; background: rgba(52, 211, 153, 0.13); border-color: rgba(52, 211, 153, 0.24); }
.tone-green::after { background: rgba(52, 211, 153, 0.16) !important; }
.tone-amber .stat-icon { color: #fbbf24; background: rgba(251, 191, 36, 0.12); border-color: rgba(251, 191, 36, 0.24); }
.tone-amber::after { background: rgba(251, 191, 36, 0.16) !important; }
.tone-violet .stat-icon { color: #a78bfa; background: rgba(167, 139, 250, 0.14); border-color: rgba(167, 139, 250, 0.26); }
.tone-violet::after { background: rgba(167, 139, 250, 0.18) !important; }
.tone-cyan .stat-icon { color: #22d3ee; background: rgba(34, 211, 238, 0.12); border-color: rgba(34, 211, 238, 0.24); }
.tone-cyan::after { background: rgba(34, 211, 238, 0.15) !important; }

/* ---------------- 迷你柱状图 ---------------- */
.chart { display: flex; align-items: flex-end; gap: 12px; height: 150px; padding-top: 10px; }
.chart-col { flex: 1 1 0; display: flex; flex-direction: column; align-items: center; gap: 8px; height: 100%; }
.chart-track {
  flex: 1 1 auto; width: 100%; display: flex; align-items: flex-end;
  border-radius: 8px; background: var(--soft); overflow: hidden;
}
.chart-bar {
  width: 100%; border-radius: 8px 8px 3px 3px; min-height: 3px;
  background: linear-gradient(180deg, var(--accent), color-mix(in srgb, var(--accent) 30%, transparent));
  box-shadow: 0 0 18px -4px color-mix(in srgb, var(--accent) 70%, transparent);
  transition: height 0.5s cubic-bezier(0.22, 1, 0.36, 1);
}
.chart-x { font-size: 11px; color: var(--muted); white-space: nowrap; }
.chart-val { font-size: 11px; color: var(--text-2); }

/* ---------------- 账户 / 列表 ---------------- */
.kv { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 9px 0; }
.kv + .kv { border-top: 1px dashed var(--line); }
.kv-key { font-size: 12.5px; color: var(--muted); }
.kv-val { font-size: 13px; font-weight: 550; color: var(--item); }
.divider { height: 1px; background: var(--line); margin: 12px 0; }

.avatar-row { display: flex; align-items: center; gap: 13px; margin-bottom: 8px; }
.avatar {
  width: 46px; height: 46px; border-radius: 14px;
  display: flex; align-items: center; justify-content: center;
  font-size: 19px; font-weight: 700; color: var(--text-strong);
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow: 0 12px 26px -14px color-mix(in srgb, var(--accent) 90%, transparent);
}

.list { display: flex; flex-direction: column; gap: 8px; }
.list-item {
  display: flex; align-items: center; gap: 10px;
  padding: 12px 14px; border-radius: 11px;
  background: var(--soft);
  border: 1px solid var(--line);
}
.list-item:hover { background: var(--soft-strong); }
.list-item.clickable { cursor: pointer; }
.list-item.clickable:hover { background: rgba(91, 140, 255, 0.10); }
.list-main { display: flex; flex-direction: column; gap: 6px; min-width: 0; flex: 1 1 auto; }
.list-title { font-size: 13px; color: var(--item); }
.list-sub { font-size: 11px; color: var(--muted); }
/* 价格标签：放大加粗 + 收入绿，一眼可辨 */
.list-tag {
  font-size: 14.5px; font-weight: 800; color: #34d399;
  white-space: nowrap; letter-spacing: .2px;
  text-shadow: 0 0 14px rgba(52, 211, 153, .35);
}
/* 订单管理页专属样式（页面容器挂 .orders-page；首页大厅共用 .list 不受影响）
   块间距与首页一致（基础 .list 8px），只加强块底色让块与块更分明 */
.orders-page .list-item { padding: 13px 16px; gap: 12px; background: var(--soft-strong); }
.orders-page .list-title { line-height: 1.6; word-break: break-all; }
/* 列表右侧动作按钮：固定尺寸不换行（窄卡片里文字不竖排、所有按钮一致） */
.list-item .btn-grab.q-btn {
  flex: none; white-space: nowrap;
  min-width: 76px; min-height: 36px; padding: 0 14px;
  justify-content: center;
}
.list-item .btn-grab.q-btn .q-icon { font-size: 16px; }
/* 删除类按钮：危险红，提示这是破坏性操作 */
.btn-del.q-btn { color: var(--pill-danger); }
.btn-del.q-btn:hover { background: rgba(239, 68, 68, 0.10); }
/* 订单管理页单号文字加深（--muted → --text-2），看单号不用眯眼 */
.orders-page .list-sub { color: var(--text-2); }
/* 历史订单的订单号：主题强调蓝 + 加粗，一眼锁定 */
.hist-mono { color: var(--menu-active) !important; font-weight: 700; letter-spacing: .3px; }

/* 「我的」页 · 近 7 日收入横向条形 */
.trend-list { display: flex; flex-direction: column; gap: 8px; }
.trend-row { display: flex; align-items: center; gap: 10px; }
.trend-day { font-size: 11.5px; color: var(--muted); width: 44px; flex: none; }
.trend-bar {
  flex: 1 1 auto; height: 10px; border-radius: 6px;
  background: var(--soft); overflow: hidden; min-width: 0;
}
.trend-fill {
  height: 100%; border-radius: 6px;
  background: linear-gradient(90deg, color-mix(in srgb, var(--accent) 55%, transparent), var(--accent));
  transition: width 0.5s cubic-bezier(0.22, 1, 0.36, 1);
}
.trend-val { font-size: 12px; color: var(--item); width: 84px; text-align: right; flex: none; white-space: nowrap; }

/* 首页订单详情（左侧栏） */
.detail-oid { font-size: 12.5px; font-weight: 600; word-break: break-all; }
.detail-rows { display: flex; flex-direction: column; gap: 7px; margin-top: 6px; }
.detail-row { display: flex; gap: 8px; font-size: 12px; align-items: flex-start; }
.detail-label { color: var(--muted); min-width: 58px; flex: none; }
.detail-value { color: var(--item); word-break: break-all; white-space: pre-wrap; min-width: 0; flex: 1 1 auto; }

.empty { text-align: center; padding: 22px 10px; color: var(--muted); font-size: 12.5px; }

/* ---------------- 表格 ---------------- */
.q-table-container, .q-table__container, .q-table__middle { background: transparent !important; }
.q-table { background: transparent !important; color: var(--item) !important; }
.q-table thead tr { background: var(--soft); }
.q-table th {
  color: var(--muted) !important; font-weight: 600 !important; font-size: 11.5px !important;
  letter-spacing: 0.6px; text-transform: uppercase; border-color: transparent !important;
}
.q-table tbody td { border-color: var(--line) !important; font-size: 12.5px !important; }
.q-table tbody tr:hover { background: var(--soft-strong) !important; }
.q-table tbody tr:nth-child(even) { background: var(--stripe); }
.q-table__bottom { border-color: transparent !important; color: var(--muted) !important; font-size: 12px; }
.q-table__bottom .q-btn { color: var(--muted); }

.status-pill {
  display: inline-flex; align-items: center; height: 22px; padding: 0 9px;
  border-radius: 999px; font-size: 11.5px; color: var(--text-3);
  background: var(--soft-strong);
}
.status-pill.ok { color: var(--pill-ok); background: rgba(52, 211, 153, 0.14); }
.status-pill.warn { color: var(--pill-warn); background: rgba(251, 191, 36, 0.14); }
.status-pill.info { color: var(--pill-info); background: rgba(96, 165, 250, 0.15); }
.status-pill.hot { color: var(--pill-hot); background: rgba(255, 112, 67, 0.16); }
.status-pill.danger { color: var(--pill-danger); background: rgba(239, 68, 68, 0.18); }

/* 订单状态下拉：选中值文字颜色与状态药丸一致（需 !important 压过 Quasar dark 默认色） */
.sta-select-info .q-field__native { color: var(--pill-info) !important; }
.sta-select-hot .q-field__native { color: var(--pill-hot) !important; }
.sta-select-danger .q-field__native { color: var(--pill-danger) !important; }

/* 下拉菜单选项配色（顺序固定：待上号/代练中/问题单/提交完成） */
.sta-menu .q-item:nth-child(2) .q-item__label { color: var(--pill-info) !important; }
.sta-menu .q-item:nth-child(3) .q-item__label { color: var(--pill-danger) !important; }
.sta-menu .q-item:nth-child(4) .q-item__label { color: var(--pill-hot) !important; }

/* 单元格内容截断：悬停全文用全局单例气泡（__jdpTipShow，见 jdp_common），
   气泡样式在 JS 里内联 —— 不依赖 Quasar tooltip（QTable slot 里会闪烁），
   也不在单元格内渲染（滚动容器 overflow 会裁剪） */
.cell-ellipsis {
  display: inline-block; max-width: 300px; vertical-align: bottom;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.jdp-tooltip { font-size: 12.5px; line-height: 1.5; word-break: break-all; }

/* ---------------- 表单控件 ---------------- */
.q-field--dark .q-field__control { background: var(--soft); border-radius: 10px; }
.q-field--dark .q-field__control:before { border-color: var(--line) !important; }
.q-field--dark .q-field__control:after { border-color: var(--accent) !important; }
/* 输入框文字兜底：!important + -webkit-text-fill-color 双保险。
   Chromium 里 input 的实际渲染色由 text-fill-color 裁决，只写 color
   会被 UA 层盖住 —— 表现为文字发暗/发白看不清。
   不按 body--dark/light 区分，直接引用随主题翻转的语义变量：
   --item 深色=#dbe2ee / 浅色=#26324a，运行时切主题立即跟随变化，
   也不依赖 body 类（避免类残留导致主题切换后颜色不刷新）。
   :where() 保持零特异性，避免压过 .sta-select-* 的状态色 !important 规则 */
:where(.q-field__native, .q-field__input) {
  color: var(--item) !important;
  -webkit-text-fill-color: var(--item) !important;
}
.q-field__input::placeholder {
  color: var(--muted) !important;
  -webkit-text-fill-color: var(--muted) !important;
}
.q-field--dark .q-field__label, .q-field--dark .q-field__marginal { color: var(--text-3); }
.q-menu { background: var(--menu-bg) !important; color: var(--item) !important; }
/* 菜单选项文字强制取主题变量色，杜绝「白底白字」（Quasar 内部色或继承导致 */
.q-menu .q-item, .q-menu .q-item__label, .q-menu .q-item__label-span,
.q-menu .q-item__section--side { color: var(--item) !important; }
/* 悬停提醒色：鼠标指到哪个选项，该选项就有高亮底色，位置一目了然 */
.q-menu .q-item:hover, .q-menu .q-item.q-manual-focusable--focused {
  background: var(--soft-strong) !important;
}
/* 下拉菜单选中项（Quasar 用主色高亮，浅色主题下浅蓝配白底看不清） */
.q-menu .q-item--active { color: var(--menu-active) !important; background: var(--soft) !important; }
.q-menu .q-item--active .q-item__label { color: var(--menu-active) !important; }
/* 字段聚焦时的浮动标签同样用主色，浅色主题下换深强调色 */
html[data-theme="light"] .q-field--focused .q-field__label { color: var(--menu-active) !important; }
.q-toggle__inner--truthy { color: var(--accent) !important; }
.q-toggle__track { opacity: 0.35; }

/* ---------------- 设置页 ---------------- */
.bg-preview {
  width: 100%; height: 132px; border-radius: 12px; border: 1px solid var(--line);
  background-color: var(--log-bg);
  background-size: cover; background-position: center;
  display: flex; align-items: center; justify-content: center;
  color: var(--muted); font-size: 12px;
  overflow: hidden;
}
.swatches { display: flex; gap: 10px; flex-wrap: wrap; }
.swatch {
  width: 28px; height: 28px; border-radius: 9px; cursor: pointer;
  border: 2px solid transparent; transition: transform 0.15s ease, border-color 0.15s ease;
}
.swatch:hover { transform: translateY(-2px); }
.swatch.active { border-color: var(--text-strong); box-shadow: 0 0 0 3px var(--soft-strong); }
.range-row { display: flex; align-items: center; gap: 14px; justify-content: space-between; }
.range-row .q-slider { flex: 1 1 auto; max-width: 220px; }
.range-val { font-size: 12px; color: var(--text-2); min-width: 48px; text-align: right; }

.segmented {
  display: inline-flex; gap: 4px; padding: 4px;
  background: var(--soft); border: 1px solid var(--line); border-radius: 12px;
}
.seg-btn {
  padding: 7px 15px; border-radius: 9px; font-size: 12.5px; color: var(--text-3); cursor: pointer;
  transition: background 0.16s ease, color 0.16s ease; white-space: nowrap;
}
.seg-btn:hover { color: var(--text-strong); background: var(--soft-strong); }
.seg-btn.active {
  color: var(--text-strong); background: color-mix(in srgb, var(--accent) 28%, transparent);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.08);
}

.toolbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
/* 设置页表单：标签独立在输入框上方（outlined dense 的浮动标签会压住值，弃用浮动标签） */
.field-label { display: block; font-size: 11.5px; color: var(--muted); margin: 0 2px 6px; }
.form-cols { display: flex; gap: 12px; align-items: flex-start; }
.form-col { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; }
.form-col-price { flex: 0 0 200px; }
/* 迷你卡片选择器（设置页「订单提醒」卡里的大厅提醒 / 微信群监听切换） */
.mini-card-row { display: flex; gap: 10px; margin-bottom: 14px; }
.mini-card {
  flex: 1 1 0; display: flex; align-items: center; justify-content: center; gap: 8px;
  padding: 10px 12px; border-radius: 12px; cursor: pointer; user-select: none;
  font-size: 12.5px; font-weight: 600; color: var(--muted);
  background: var(--soft); border: 1px solid var(--line);
  transition: background .15s, border-color .15s, color .15s, box-shadow .15s;
}
.mini-card:hover { background: var(--soft-strong); color: var(--item); }
.mini-card.active {
  color: var(--accent);
  border-color: color-mix(in srgb, var(--accent) 45%, transparent);
  background: color-mix(in srgb, var(--accent) 12%, transparent);
  box-shadow: 0 8px 20px -12px color-mix(in srgb, var(--accent) 70%, transparent);
}
.mini-card-icon { font-size: 17px !important; }
.hint { font-size: 11.5px; color: var(--muted); line-height: 1.6; }
.tip {
  display: flex; gap: 9px; padding: 11px 13px; border-radius: 11px;
  background: color-mix(in srgb, var(--accent) 10%, transparent);
  border: 1px solid color-mix(in srgb, var(--accent) 22%, transparent);
  font-size: 12px; color: var(--text-2); line-height: 1.6;
}

/* ---------------- 上传控件 ---------------- */
.hidden-uploader {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; opacity: 0; pointer-events: none;
}
.q-uploader {
  width: 100%; border-radius: 10px !important; border: 1px solid var(--line) !important;
  background: var(--soft) !important; box-shadow: none !important;
  color: var(--text-2) !important;
}
.q-uploader__header { background: transparent !important; border: none !important; }
.q-uploader__header-content { padding: 0 10px !important; }
.q-uploader__list { display: none !important; }
.q-uploader__dnd { display: none !important; }
.q-uploader .q-btn { color: var(--text-2) !important; }

/* ---------------- 日志 ---------------- */
.crawl-log {
  width: 100%; height: 168px; border-radius: 11px;
  background: var(--log-bg); border: 1px solid var(--line);
  font-family: "Cascadia Code", "JetBrains Mono", Consolas, monospace; font-size: 12px;
  color: var(--muted); padding: 10px 12px; overflow-y: auto;
}
.crawl-log > div { white-space: pre-wrap; word-break: break-all; }

/* ---- 鸣潮服务器切换弹窗 ---- */
.ww-switch-log {
  height: 230px;
  background: var(--log-bg); border: 1px solid var(--line); border-radius: 11px;
  font-family: "Cascadia Code", "JetBrains Mono", Consolas, monospace; font-size: 12px;
  color: var(--text-2); padding: 8px 10px;
}
.ww-switch-log > div { white-space: pre-wrap; word-break: break-all; }
.ww-server-progress { color: var(--accent); }
.ww-server-btn.q-btn { border: 1px solid var(--line); border-radius: 10px; }

.q-notification { border-radius: 12px !important; background: var(--notify-bg) !important; color: var(--text) !important; }
.q-icon { line-height: 1; }

/* ---------------- 登录界面 ---------------- */
.login-titlebar {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 4px;
  height: 36px;
  padding: 0 6px 0 10px;
  background: transparent;  /* 登录页标题栏同样透明 */
  user-select: none;
}

.login-titlebar-spacer {
  flex: 1 1 auto;
  display: block;
  height: 100%;
}

.login-container {
  flex: 1 1 auto;
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  box-sizing: border-box;
}

.login-card {
  width: 100%;
  max-width: 380px;
  background: rgba(var(--panel-rgb), 0.85);
  border: 1px solid var(--line);
  border-radius: 20px;
  padding: 40px 32px 28px;
  backdrop-filter: blur(20px) saturate(140%);
  box-shadow: 0 24px 60px -30px rgba(0, 0, 0, 0.85),
              inset 0 1px 0 rgba(255, 255, 255, 0.06);
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.login-card .q-field--dark .q-field__control {
  background: var(--soft);
  border-radius: 10px;
  padding: 4px 12px;
  min-height: 42px;
}

.login-card .q-field--dark .q-field__native,
.login-card .q-field--dark .q-field__input {
  color: var(--item);
  font-size: 13.5px;
}

.login-card .q-field--dark .q-field__label,
.login-card .q-field--dark .q-field__marginal {
  color: var(--muted);
  font-size: 12px;
}

.remember-check {
  margin: 4px 0 -4px;
}

.remember-check .q-checkbox__label {
  color: var(--text-2);
  font-size: 12.5px;
}

.login-button.q-btn {
  text-transform: none;
  font-weight: 600;
  font-size: 14px;
  color: #fff;
  border-radius: 12px;
  padding: 10px 18px;
  min-height: 44px;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow: 0 12px 28px -10px color-mix(in srgb, var(--accent) 90%, transparent);
  letter-spacing: 0.5px;
}
.login-button.q-btn:hover { filter: brightness(1.08); }
.login-button.q-btn .q-icon { font-size: 18px; }
.login-button.q-btn:disabled { opacity: 0.6; cursor: not-allowed; }

.login-status {
  font-size: 12px;
  color: var(--muted);
  min-height: 16px;
  text-align: left;
}

.login-footer {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--line);
}

.login-hint {
  font-size: 11px;
  color: var(--muted);
  line-height: 1.6;
}

/* 我的订单 · 顶部金额统计 chips（总金额 / 验收 / 代肝中） */
.sum-chips {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin: 2px 0 10px;
}

.sum-chip {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  font-size: 12px;
  color: var(--text-2);
  background: var(--soft);
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 4px 12px;
  line-height: 1.5;
}

.sum-chip b {
  color: var(--text-strong);
  font-weight: 600;
  font-size: 12.5px;
}

.sum-chip i {
  font-style: normal;
  font-size: 11px;
  color: var(--muted);
}

/* 首页大厅订单悬停详情 */
.q-tooltip.hall-tip {
  background: rgba(24, 27, 35, .96) !important;
  border: 1px solid rgba(255, 255, 255, .08);
  border-radius: 12px;
  padding: 12px 14px;
  max-width: 360px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, .5);
}

.hall-tip-title {
  font-size: 14px;
  font-weight: 600;
  color: #fff;
  line-height: 1.5;
  margin-bottom: 6px;
  white-space: pre-wrap;
  word-break: break-all;
}

.hall-tip-line {
  font-size: 12.5px;
  color: #a8b1c0;
  line-height: 1.6;
}

.hall-tip-price {
  font-size: 15px;
  font-weight: 700;
  color: #34d399;
  margin-top: 6px;
}

.hall-tip-mono {
  font-size: 11px;
  color: #6b7280;
  margin-top: 4px;
  letter-spacing: .3px;
}

/* 私单页：列表卡片网格 */
.pv-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: 14px;
}

.pv-card {
  background: rgba(var(--panel-rgb), var(--panel-alpha));
  border: 1px solid var(--line);
  border-radius: 14px;
  overflow: hidden;
  transition: border-color .15s, transform .15s;
  cursor: pointer;
}

.pv-card:hover {
  border-color: var(--accent);
  transform: translateY(-2px);
}

.pv-cover {
  aspect-ratio: 4 / 3;
  object-fit: cover;
  display: block;
}

.pv-cover-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--muted);
  background: var(--soft);
}

.pv-info {
  padding: 10px 12px 2px;
  min-width: 0;
}

.pv-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-strong);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.pv-meta {
  font-size: 11px;
  color: var(--muted);
  margin-top: 2px;
}

.pv-note {
  font-size: 11px;
  color: var(--text-2);
  margin-top: 4px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.pv-note-editor textarea {
  font-size: 12.5px;
  color: var(--text-strong);
}

.pv-actions {
  padding: 4px 8px 6px;
  justify-content: flex-end;
  gap: 2px;
}

/* 私单详情：缩略图墙 */
.pv-thumb-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(132px, 1fr));
  gap: 12px;
}

.pv-thumb {
  position: relative;
  aspect-ratio: 1;
  border-radius: 10px;
  overflow: hidden;
  border: 1px solid var(--line);
  cursor: zoom-in;
}

.pv-thumb > .nicegui-image {
  width: 100%;
  height: 100%;
}

.pv-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.pv-thumb-del {
  position: absolute !important;
  top: 2px;
  right: 2px;
  background: rgba(0, 0, 0, .55);
  border-radius: 50%;
  opacity: 0;
  transition: opacity .15s;
}

.pv-thumb:hover .pv-thumb-del {
  opacity: 1;
}

/* 私单大图预览 */
.pv-preview-card {
  max-width: min(92vw, 980px);
}

.pv-preview-img {
  max-width: min(88vw, 940px);
  max-height: 72vh;
  object-fit: contain;
}
"""
