"""集鸡蛋铺接单助手 · 游戏一键启动：鸣潮路径自动查找 + 独立进程启动。

启动目标是游戏目录里的引导程序 Wuthering Waves.exe（与 OK-WW 同款方案）：
Client-Win64-Shipping.exe 带 requireAdministrator 清单且需启动器校验，直接拉起会报
WinError 740 或被拒；引导程序必须以管理员权限启动（runas），并携带 -krqlv=<包体>
参数（新版启动器校验，NGA 2026-10 确认，OK-WW 同款实现，缺省会退回 hd）。
进程检测仍以 Client-Win64-Shipping.exe 为准（这才是游戏本体进程）。
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import string
import subprocess
import winreg
from pathlib import Path

from jdp_common import SETTINGS, save_settings

GAME_EXE_NAME = 'Client-Win64-Shipping.exe'   # 游戏本体进程（用于检测是否在运行）
BOOTSTRAP_EXE_NAME = 'Wuthering Waves.exe'    # 引导程序（实际启动目标）
GAME_LABEL = '鸣潮'
GAME_PACKAGES = ('sd', 'hd', 'uhd')           # 启动器包体分档（-krqlv 参数取值）

# 库街区/KRLauncher 注册表（最可靠）：每个游戏渠道子键下记录游戏安装目录
_KRLAUNCHER_KEY = r'SOFTWARE\kurogame\KRLauncher'
# 注册表卸载表位置（鸣潮官方启动器安装会在这里留下卸载项）
_UNINSTALL_KEYS = (
    (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'),
    (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'),
    (winreg.HKEY_CURRENT_USER, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'),
)
# 命中判定：卸载项 DisplayName / InstallLocation / DisplayIcon 含这些关键词
_GAME_KEYWORDS = ('鸣潮', 'Wuthering Waves', 'Kuro', '库街区')
# 启动器安装目录下引导程序的固定相对位置
_BOOT_PATH_PARTS = ('Wuthering Waves Game', BOOTSTRAP_EXE_NAME)
# 常见安装目录模板（按盘符 × 常见父目录组合探测）
_COMMON_PATH_TEMPLATES = (
    r'{d}\Program Files\Wuthering Waves\Wuthering Waves Game',
    r'{d}\Program Files (x86)\Wuthering Waves\Wuthering Waves Game',
    r'{d}\Wuthering Waves\Wuthering Waves Game',
    r'{d}\Wuthering Waves Game',
    r'{d}\Games\Wuthering Waves\Wuthering Waves Game',
    r'{d}\Game\Wuthering Waves\Wuthering Waves Game',
)


def _reg_value(item, field: str) -> str:  # noqa: ANN001 - winreg 句柄
    try:
        return str(winreg.QueryValueEx(item, field)[0])
    except OSError:
        return ''


def _krlauncher_dirs() -> list[Path]:
    """读取库街区启动器注册表，返回各渠道记录的游戏安装目录。"""
    found: list[Path] = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _KRLAUNCHER_KEY) as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                sub = winreg.EnumKey(root, i)
                try:
                    with winreg.OpenKey(root, sub) as item:
                        path = _reg_value(item, 'SingleLauncherInstallPath')
                        if path:
                            found.append(Path(path))
                except OSError:
                    continue
    except OSError:
        pass
    return found


def _reg_uninstall_dirs() -> list[Path]:
    """扫描卸载表，返回鸣潮相关安装目录（含 DisplayIcon 指向的 exe 路径）。"""
    found: list[Path] = []
    for hive, path in _UNINSTALL_KEYS:
        try:
            with winreg.OpenKey(hive, path) as root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    sub = winreg.EnumKey(root, i)
                    try:
                        with winreg.OpenKey(root, sub) as item:
                            name = _reg_value(item, 'DisplayName')
                            if not name or not any(k in name for k in _GAME_KEYWORDS):
                                continue
                            # InstallLocation 是安装目录；DisplayIcon 可能是 exe 或带 ",0" 后缀
                            for field in ('InstallLocation', 'DisplayIcon'):
                                value = _reg_value(item, field)
                                if value:
                                    value = value.strip().strip('"')
                                    if field == 'DisplayIcon':
                                        # DisplayIcon 常带图标索引后缀（如 "...exe,0"）
                                        value = value[:value.rfind(',')] if value.rfind(',') > 0 else value
                                    if value:
                                        found.append(Path(value))
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def _search_exe(root: Path, name: str, depth: int = 2) -> Path | None:
    """在目录内限深搜索指定 exe（游戏安装目录文件很多，不能无限递归）。"""
    if depth < 0 or not root.is_dir():
        return None
    target = root / name
    if target.exists():
        return target
    try:
        for entry in os.scandir(root):
            if entry.is_dir(follow_symlinks=False):
                hit = _search_exe(Path(entry.path), name, depth - 1)
                if hit:
                    return hit
    except OSError:
        pass
    return None


def _read_launcher_config(path: Path, encoded: bool = False) -> dict:
    """读启动器配置 JSON；platform_ui_state.bin 是 base64 + XOR 0x63 混淆的 UI 状态。"""
    try:
        data = path.read_bytes()
        if encoded:
            data = bytes(value ^ 0x63 for value in base64.b64decode(data, validate=True))
        config = json.loads(data.decode('utf-8-sig'))
        return config if isinstance(config, dict) else {}
    except (OSError, ValueError, UnicodeError):
        return {}


def detect_game_package(game_exe_path: Path) -> str | None:
    """读启动器记录的当前包体分档（sd/hd/uhd），同 OK-WW detect_game_package。"""
    game_folder = Path(game_exe_path).parent
    state = _read_launcher_config(
        game_folder.parent / 'kr_game_cache' / 'platform_ui_state.bin', encoded=True)
    active = state.get('activeGameScope')
    recent_games = state.get('recentGames')
    recent = recent_games.get('Aki') if isinstance(recent_games, dict) else None
    for scope in (active, recent):
        if not isinstance(scope, dict):
            continue
        if scope is active and scope.get('gameIdentity') != 'Aki':
            continue
        package = scope.get('bundleName')
        if isinstance(package, str) and package.lower() in GAME_PACKAGES:
            return package.lower()
    # 下载清单只在包体唯一时才可信
    manifest = _read_launcher_config(game_folder / 'launcherDownloadConfig.json')
    bundles = manifest.get('bundles')
    if isinstance(bundles, dict):
        packages = {name.lower() for name in bundles if name.lower() in GAME_PACKAGES}
        if len(packages) == 1:
            return packages.pop()
    return None


def get_game_launch_arguments(exe: Path) -> str:
    """启动参数：-krqlv=<包体>（新版启动器校验必需，检测失败退回 hd）。"""
    return f'-krqlv={detect_game_package(exe) or "hd"}'


def _common_path_probes() -> list[Path]:
    drives = (d for d in string.ascii_uppercase if os.path.exists(f'{d}:\\'))
    return [Path(tpl.format(d=f'{d}:')) / BOOTSTRAP_EXE_NAME
            for d in drives for tpl in _COMMON_PATH_TEMPLATES]


def find_game_exe(refresh: bool = False) -> Path | None:
    """定位引导程序 Wuthering Waves.exe。refresh=True 忽略缓存重新查找。"""
    if not refresh:
        saved = str(SETTINGS.get('game_exe') or '')
        if saved.lower().endswith('.exe') and Path(saved).exists():
            return Path(saved)
    # 1) 库街区启动器注册表：SingleLauncherInstallPath 就是游戏安装目录
    for loc in _krlauncher_dirs():
        hit = loc.joinpath(*_BOOT_PATH_PARTS)
        if hit.exists():
            save_game_exe(str(hit))
            return hit
        hit = _search_exe(loc, BOOTSTRAP_EXE_NAME)
        if hit:
            save_game_exe(str(hit))
            return hit
    # 2) 注册表卸载表：鸣潮相关安装目录内限深搜索引导程序
    for loc in _reg_uninstall_dirs():
        if loc.is_file():
            # DisplayIcon 指向 exe（通常是启动器）：引导程序在它旁边或子目录里
            hit = loc if loc.name == BOOTSTRAP_EXE_NAME else _search_exe(loc.parent, BOOTSTRAP_EXE_NAME)
        else:
            hit = _search_exe(loc, BOOTSTRAP_EXE_NAME)
        if hit:
            save_game_exe(str(hit))
            return hit
    # 3) 常见路径探测
    for probe in _common_path_probes():
        if probe.exists():
            save_game_exe(str(probe))
            return probe
    return None


def save_game_exe(path: str) -> bool:
    """手动选择的路径存入设置（校验是 exe 且存在）。"""
    exe = Path(path)
    if exe.exists() and exe.suffix.lower() == '.exe':
        SETTINGS['game_exe'] = str(exe)
        save_settings()
        return True
    return False


def is_game_running() -> bool:
    """检查鸣潮游戏本体是否正在运行（tasklist 按映像名过滤）。"""
    try:
        out = subprocess.run(
            ['tasklist', '/FI', f'IMAGENAME eq {GAME_EXE_NAME}', '/NH'],
            capture_output=True, text=True, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW)
        return GAME_EXE_NAME.lower() in (out.stdout or '').lower()
    except Exception:  # noqa: BLE001 - 查询失败按未运行处理
        return False


def launch_game() -> tuple[bool, str]:
    """启动游戏（经引导程序 Wuthering Waves.exe）。返回 (是否成功, 提示消息)。"""
    exe = find_game_exe()
    if exe is None:
        return False, (f'未找到{GAME_LABEL}引导程序，请手动选择游戏目录下的 '
                       f'{BOOTSTRAP_EXE_NAME}（不要选 Client-Win64-Shipping.exe）')
    try:
        # runas 强制走 UAC 提权 + -krqlv=<包体> 参数（新版启动器校验必需）
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, 'runas', str(exe), get_game_launch_arguments(exe),
            str(exe.parent), 1)  # SW_SHOWNORMAL
        if ret > 32:
            return True, f'{GAME_LABEL}已启动'
        return False, f'启动失败（ShellExecute 返回 {ret}）'
    except OSError as exc:
        return False, f'启动失败：{exc}'
