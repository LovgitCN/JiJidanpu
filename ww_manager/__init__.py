"""鸣潮服务器管理核心（vendor 自 timetetng/wutheringwaves-cli-manager，MIT）。

只保留了切换服务器所需的模块（config/core/download/verify/chunk_repair/
incremental），去掉了 typer/prompt_toolkit 的 CLI 层；进度条经 _bridge 转发给
宿主 UI，不再依赖终端渲染。
"""

from ww_manager.config import APPID_TO_SERVER, SERVER_CONFIGS
from ww_manager.core import (
    ConfigError,
    DiskSpaceError,
    NetworkError,
    WGameManager,
    WWError,
)

__all__ = [
    'APPID_TO_SERVER',
    'SERVER_CONFIGS',
    'ConfigError',
    'DiskSpaceError',
    'NetworkError',
    'WGameManager',
    'WWError',
]
