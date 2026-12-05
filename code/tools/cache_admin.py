# -*- coding: utf-8 -*-
r"""高频网络缓存管理（`cli.py cache`）：看体积、迁移旧 JSON、按龄清理。

实现全部在 `code/common/cache_store.py`；这里只做入口稳定与默认路径，
避免 `cli.py` 直接指向共享库。用法::

    python code/cli.py cache stats
    python code/cli.py cache migrate              # 旧 JSON → SQLite（保留旧文件）
    python code/cli.py cache migrate --delete-legacy
    python code/cli.py cache prune --days 180     # 演练：只报将删多少
    python code/cli.py cache prune --days 180 --commit
    python code/cli.py cache vacuum
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'common'))
import textio  # noqa: E402,F401  UTF-8 stdio 唯一入口
import cache_store  # noqa: E402


def main(argv=None):
    return cache_store.main(argv)


if __name__ == '__main__':
    sys.exit(main())
