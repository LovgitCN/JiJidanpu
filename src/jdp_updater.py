r"""集鸡蛋铺接单助手 · 应用内更新（打包版专用）。

仓库 LovgitCN/JiJidanpu（公开）：启动时对比 GitHub main 分支最新 commit 和
app\version.json 记录的 commit，有新版就从 codeload 下载源码 zip，覆盖业务
代码目录 app\，重启生效。exe 本体（引导器 + 三方依赖）不参与更新。

源码模式（D:\GetWeb）不使用本模块——更新自己就是 git pull。
"""

from __future__ import annotations

import calendar
import json
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any, Callable

import requests

from jdp_common import SETTINGS

REPO = 'LovgitCN/JiJidanpu'
COMMITS_API = f'https://api.github.com/repos/{REPO}/commits/main'
RELEASES_API = f'https://api.github.com/repos/{REPO}/releases/latest'
ZIP_URL = f'https://codeload.github.com/{REPO}/zip/refs/heads/main'
# 下载镜像回退（gh-proxy 类前缀站，逐个尝试直到成功——国内直连 GitHub 不稳）
_ZIP_MIRRORS = [
    ZIP_URL,
    f'https://ghproxy.net/https://github.com/{REPO}/archive/refs/heads/main.zip',
    f'https://mirror.ghproxy.com/https://github.com/{REPO}/archive/refs/heads/main.zip',
    f'https://gh-proxy.com/https://github.com/{REPO}/archive/refs/heads/main.zip',
]
# 连接 6 秒 / 读 5 秒快速失败——被墙连接「连得上但不回数据」，读超时过长
# 会把整条回退链拖成几十秒（体感卡死）；API 响应正常远小于 1 秒
TIMEOUT = (6, 5)


def _gitee_repo() -> str:
    return str(SETTINGS.get('gitee_repo') or '').strip().strip('/')


def _app_dir() -> Path:
    from jdp_common import APP_DIR  # noqa: PLC0415 - 延迟 import 避免引导期耦合
    return APP_DIR


def _version_file() -> Path:
    return _app_dir() / 'version.json'


def current_commit() -> dict[str, str]:
    """本地 app 目录的版本信息（无记录返回空 dict）。"""
    try:
        data = json.loads(_version_file().read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def check_remote() -> dict[str, Any] | None:
    """查询远端最新 commit：{'sha','msg','date'}；网络失败返回 None。

    优先 Gitee（国内直连快，公开仓库匿名可读 branches API），
    未配置或失败再回退 GitHub。
    """
    repo = _gitee_repo()
    if repo:
        try:
            resp = requests.get(
                f'https://gitee.com/api/v5/repos/{repo}/branches/main',
                timeout=TIMEOUT)
            if resp.status_code == 200:
                payload = resp.json() or {}
                top = payload.get('commit') or {}
                info = top.get('commit') or {}
                sha = str(top.get('sha') or payload.get('sha') or '')
                msg = str((info.get('message') or '')).splitlines()[0][:100]
                if sha:
                    return {'sha': sha, 'msg': msg, 'date': ''}
        except (requests.RequestException, ValueError, IndexError):
            pass  # Gitee 失败回退 GitHub
    try:
        resp = requests.get(COMMITS_API, timeout=TIMEOUT,
                            headers={'Accept': 'application/vnd.github+json'})
    except requests.RequestException:
        return None
    if resp.status_code != 200:
        return None
    payload = resp.json() or {}
    commit = payload.get('commit') or {}
    # GitHub 返回 UTC；timegm 按 UTC 解析成时间戳，localtime 转回本地（北京时间）
    utc_ts = calendar.timegm(time.strptime(
        (commit.get('author') or {}).get('date', '1970-01-01T00:00:00Z')
        [:19], '%Y-%m-%dT%H:%M:%S'))
    return {
        'sha': str(payload.get('sha') or ''),
        'msg': str((commit.get('message') or '').splitlines()[0][:100]),
        'date': time.strftime('%m-%d %H:%M', time.localtime(utc_ts)),
    }


def check_release() -> dict[str, str] | None:
    """查最新 GitHub Release：{tag, url}；失败返回 None。

    Release = 大版本（完整安装包，变更说明写在 Release 页），tag 形如 v1.0.0。
    """
    try:
        resp = requests.get(RELEASES_API, timeout=TIMEOUT,
                            headers={'Accept': 'application/vnd.github+json'})
    except requests.RequestException:
        return None
    if resp.status_code != 200:
        return None
    payload = resp.json() or {}
    tag = str(payload.get('tag_name') or '')
    if not tag:
        return None
    return {'tag': tag, 'url': str(payload.get('html_url') or '')}


def has_update() -> dict[str, Any] | None:
    r"""有可用更新时返回更新类型，否则 None（含网络失败）。

    - {'type': 'major', 'tag', 'url'}：远端最新 Release 的 tag 与本地
      version.json 记录的 version 不同 → 大版本，需要下载安装包重装
      （exe 本体可能变化，应用内覆盖 app 目录不够）；
    - {'type': 'minor'}：Release 版本相同但 main 有新 commit → 小改动，
      应用内增量更新（只覆盖 app\ 目录）。

    两个查询并行发（国内网络慢，串行等两轮太折磨）；全连不上时抛
    RuntimeError（调用方区分「确认无更新」与「网络失败」，不再误报）。
    """
    local = current_commit()
    ex = ThreadPoolExecutor(max_workers=2)
    rel_future = ex.submit(check_release)
    remote_future = ex.submit(check_remote)
    try:
        rel = rel_future.result(timeout=25)
    except (FutureTimeout, Exception):  # noqa: BLE001 - 超时/失败都当查不到
        rel = None
    try:
        remote = remote_future.result(timeout=25)
    except (FutureTimeout, Exception):  # noqa: BLE001
        remote = None
    finally:
        ex.shutdown(wait=False)  # 不等挂死的线程，UI 层立即拿到结果
    if rel is None and remote is None:
        raise RuntimeError('无法连接 GitHub（国内网络波动），请稍后重试')
    if rel and rel['tag'] != (local.get('version') or ''):
        return {'type': 'major', 'tag': rel['tag'], 'url': rel['url']}
    if remote is None:
        raise RuntimeError('GitHub 连接不稳定（查不到最新提交），请稍后重试')
    if remote['sha'] != (local.get('sha') or ''):
        return {'type': 'minor'}
    return None


def _copy_from_zip(zip_path: Path, log: Callable[[str], None]) -> None:
    r"""把 zip 里的业务代码覆盖到 app 目录（src\*.py 平铺 + src\ww_manager + assets）。

    仓库里业务代码在 src\ 子目录，app\ 是平铺的：拷贝时去掉 src\ 前缀。
    """
    app_dir = _app_dir()
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        root = names[0].split('/')[0]  # GitHub zip 根目录：JiJidanpu-main
        extracted = 0
        for name in names:
            rel = name[len(root) + 1:] if name.startswith(root + '/') else None
            if not rel or name.endswith('/'):
                continue
            parts = rel.split('/')
            # 白名单：src/**（去前缀平铺，ww_manager 保持子包）、assets/**（背景
            # 图 backgrounds 是用户数据，跳过）
            if parts[0] == 'src' and len(parts) > 1:
                rel = rel[len('src/'):]          # src\xxx.py → xxx.py
                parts = parts[1:]
            elif parts[0] == 'assets' and 'backgrounds' not in parts:
                pass
            else:
                continue
            if not rel or name.endswith('/'):
                continue
            target = app_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(name) as src, open(target, 'wb') as dst:
                shutil.copyfileobj(src, dst)
            extracted += 1
    log(f'已更新 {extracted} 个文件')


def apply_update(log: Callable[[str], None],
                 progress: Callable[[int], None] | None = None) -> None:
    r"""下载并应用更新包：覆盖 app\ 目录 + 写 version.json。失败抛异常。

    progress(downloaded_bytes)：下载进度回调（后台线程调用）。
    codeload 是 chunked 响应没有总大小，UI 层只能显示已下载量。
    """
    app_dir = _app_dir()
    remote = check_remote()
    if not remote:
        raise RuntimeError('无法连接 GitHub，请检查网络后重试')
    log('下载更新包…')
    with tempfile.TemporaryDirectory() as tmp:
        zip_path = Path(tmp) / 'update.zip'
        # 下载源回退：Gitee（若配置，国内最快）→ 直连 codeload → gh-proxy 镜像
        last_err = ''
        done = False
        sources = list(_ZIP_MIRRORS)
        repo = _gitee_repo()
        if repo:
            sources.insert(0, f'https://gitee.com/{repo}/repository/archive/main.zip')
        for url in sources:
            try:
                with requests.get(url, stream=True, timeout=(6, 60)) as resp:
                    if resp.status_code != 200:
                        host = url.split('//')[1].split('/')[0]
                        last_err = f'{host} 返回 HTTP {resp.status_code}'
                        continue
                    with open(zip_path, 'wb') as f:
                        for chunk in resp.iter_content(64 * 1024):
                            if chunk:
                                f.write(chunk)
                                if progress:
                                    progress(f.tell())
                done = True
                break
            except requests.RequestException as exc:
                last_err = str(exc)
                continue
        if not done:
            raise RuntimeError(f'下载失败（各下载源均不可达）：{last_err}')
        log('应用更新（覆盖业务代码）…')
        _copy_from_zip(zip_path, log)
    _version_file().write_text(json.dumps({
        'version': current_commit().get('version') or '',  # 大版本号：仅安装包更新时变
        'sha': remote['sha'], 'msg': remote['msg'],
        'time': time.strftime('%Y-%m-%d %H:%M'),
    }, ensure_ascii=False), encoding='utf-8')
    log(f'更新完成：{remote["sha"][:7]} {remote["msg"]}')


def restart_app() -> None:
    """延迟 2 秒重启 exe：先按映像名清掉所有残留进程，再启动新实例。

    要点：
    - 主进程 os._exit(0) 只杀自己，NiceGUI 原生模式的**窗口子进程**不会被带
      走（同名 exe 的孤儿进程，会一直卡着），所以用 taskkill /F /IM 按
      映像名兜底清场后再 start；
    - 必须用单一字符串命令：列表形式会经 list2cmdline 给整串加引号转义，
      cmd /c 解析时把 start "" 的空标题引号剥坏，变成打开 '\\' 弹系统错误框。
    """
    exe = Path(sys.executable) if getattr(sys, 'frozen', False) else None
    if not exe:
        return
    name = exe.name
    cmdline = (f'cmd /c timeout /t 2 /nobreak >nul & taskkill /F /IM "{name}" >nul 2>&1 '
               f'& start "" "{exe}"')
    # CREATE_BREAKAWAY_FROM_JOB：重启链的 cmd 必须脱离主进程的 Job——
    # 主进程 os._exit 会触发「关闭即全杀」，不脱离的话 cmd 会被连带杀掉，
    # taskkill 清场和 start 重启都执行不到（Job 已设 SILENT_BREAKAWAY_OK）。
    # 个别环境（进程已在外层 Job 且不允许脱离）会拒绝创建，降级普通方式。
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
             | 0x01000000)  # CREATE_BREAKAWAY_FROM_JOB
    try:
        subprocess.Popen(cmdline, creationflags=flags)
    except OSError:
        subprocess.Popen(cmdline, creationflags=subprocess.CREATE_NO_WINDOW
                         | subprocess.DETACHED_PROCESS)
