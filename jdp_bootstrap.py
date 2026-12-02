r"""集鸡蛋铺接单助手 · 引导器（PyInstaller 打包唯一入口）。

exe 本体只包含引导逻辑和三方依赖；业务代码外置在 exe 旁的 app\ 目录，
应用内「检查更新」只覆盖该目录，业务改动无需重新打包。

引导流程：
    1. freeze_support() 最先调用（multiprocessing spawn 子进程引导后即退出）
    2. 设 JDP_APP_DIR / JDP_DATA_DIR 环境变量（jdp_common 据此定位目录）
    3. 把 app\ 及 app\site-packages\ 插到 sys.path 最前面（业务 import 优先）
    4. runpy 执行 app\Jidanpu_UI.py（其 __main__ 分支处理 --crawl 等子进程 argv）
"""

from __future__ import annotations

import multiprocessing
import os
import runpy
import sys
from pathlib import Path

multiprocessing.freeze_support()

EXE_DIR = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) \
    else Path(__file__).resolve().parent
# 打包版业务代码在 exe 旁 app\；源码模式（本文件在仓库根）在 src\
APP_DIR = Path(os.environ.get('JDP_APP_DIR')
               or EXE_DIR / ('app' if getattr(sys, 'frozen', False) else 'src'))

if not (APP_DIR / 'Jidanpu_UI.py').exists():
    # app 目录缺失（绿色安装只拷了 exe，或更新被杀软隔离）：给出明确指引
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            0,
            f'未找到业务代码目录：\n{APP_DIR}\n\n'
            '请重新运行安装/更新包，或确认杀毒软件没有隔离 app 文件夹。',
            '集鸡蛋铺接单助手', 0x10)  # 0x10 = MB_ICONERROR
    except Exception:
        pass
    sys.exit(1)

os.environ['JDP_APP_DIR'] = str(APP_DIR)
os.environ.setdefault('JDP_DATA_DIR', str(EXE_DIR))
# 业务代码与随更新包分发的纯 Python 依赖优先于 exe 内嵌模块
for p in (APP_DIR, APP_DIR / 'site-packages'):
    if p.is_dir():
        sys.path.insert(0, str(p))

# 主进程绑进「退出即全杀子进程」的 Job（窗口 / cpu_bound fork 不留孤儿）
try:
    import jdp_common
    jdp_common.bind_kill_on_close_job()
except Exception:
    pass

runpy.run_path(str(APP_DIR / 'Jidanpu_UI.py'), run_name='__main__')
