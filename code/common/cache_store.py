# -*- coding: utf-8 -*-
r"""高频网络缓存的 SQLite 后端（ImmersionKit / Jisho / 本地模型精排等）。

为什么换掉「一请求一个 JSON 文件」
--------------------------------
`data/immersion/cache/` 曾累积 **17,988 个零散 JSON、748 MB**（2026-12 实测）。
Windows NTFS 下遍历/删除这种目录很慢，备份、杀毒、`Get-ChildItem -Recurse`
都会被拖住；每个文件只有几十到几百 KB，元数据开销比正文还大。

本模块把「key → JSON」收进一个 SQLite 库：

* 正文用 **zlib 压缩后存 BLOB**（仍可读，体积通常降到 1/3 以下）；
* 一个连接一个线程（`threading.local`），WAL 模式，并发抓取不会互相锁死；
* `get` 命中时顺手更新 `accessed_at`（一小时节流），`prune` 才能按「最近用过」清；
* 旧 JSON 缓存**不丢**：`migrate_dir()` 可批量导入，`immersion_api` 在 DB 没命中时
  仍会回退读旧文件并顺手导入。

刻意不做的事
------------
* **不自动删旧文件**：`migrate_dir(delete=True)` 才删，且只删「成功导入」的那些。
* **不缓存敏感内容**：这里只存网络返回的公开对白/词典 JSON。
* **不改变缓存键算法**：键仍是 `sha1(path?query)[:20]`，与旧文件名一一对应，
  所以迁移前后命中同一批请求。

CLI（也可经 `python code/cli.py cache`）::

    python code/common/cache_store.py stats
    python code/common/cache_store.py migrate --delete-legacy
    python code/common/cache_store.py prune --days 180 --commit
    python code/common/cache_store.py vacuum
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import zlib

import textio  # noqa: F401  UTF-8 stdio 唯一入口（本文件也能直接跑）

#: 默认库位置（调用方可覆盖；测试用临时文件）。
DEFAULT_PATH = os.path.join('data', 'immersion', 'cache.sqlite3')

_SCHEMA = """
CREATE TABLE IF NOT EXISTS cache (
    key         TEXT PRIMARY KEY,
    body        BLOB NOT NULL,
    raw_size    INTEGER NOT NULL,
    created_at  REAL NOT NULL,
    accessed_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cache_accessed ON cache(accessed_at);
"""


def _delete_all(paths):
    n = 0
    for path in paths:
        try:
            os.remove(path)
            n += 1
        except OSError:
            pass
    return n


class CacheStore:
    """一个 SQLite 键值缓存；线程安全（每线程一个连接）。"""

    def __init__(self, path=DEFAULT_PATH, timeout=30.0):
        self.path = os.path.abspath(path)
        self.timeout = float(timeout)
        self._local = threading.local()
        self._schema_ready = False
        self._lock = threading.Lock()

    # ---- 连接 / 初始化 ---------------------------------------------------
    def _conn(self):
        conn = getattr(self._local, 'conn', None)
        if conn is not None:
            return conn
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=self.timeout)
        conn.isolation_level = None          # 自动提交：单条 put 不需要手工 commit
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA synchronous=NORMAL')
        conn.execute('PRAGMA busy_timeout=%d' % int(self.timeout * 1000))
        if not self._schema_ready:
            with self._lock:
                if not self._schema_ready:
                    conn.executescript(_SCHEMA)
                    self._schema_ready = True
        self._local.conn = conn
        return conn

    def close(self):
        conn = getattr(self._local, 'conn', None)
        if conn is not None:
            try:
                conn.close()
            finally:
                self._local.conn = None

    # ---- 读写 ------------------------------------------------------------
    @staticmethod
    def _encode(obj):
        raw = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        return zlib.compress(raw, 6), len(raw)

    @staticmethod
    def _decode(body):
        return json.loads(zlib.decompress(body).decode('utf-8'))

    def get(self, key, default=None):
        """命中返回解析后的对象；未命中或坏数据返回 default。"""
        conn = self._conn()
        row = conn.execute(
            'SELECT body, accessed_at FROM cache WHERE key=?', (str(key),)).fetchone()
        if row is None:
            return default
        body, accessed = row
        try:
            obj = self._decode(body)
        except (zlib.error, ValueError, UnicodeDecodeError):
            return default
        now = time.time()
        if now - float(accessed or 0) > 3600:
            conn.execute('UPDATE cache SET accessed_at=? WHERE key=?', (now, str(key)))
        return obj

    def put(self, key, obj):
        body, raw_size = self._encode(obj)
        now = time.time()
        self._conn().execute(
            'INSERT OR REPLACE INTO cache(key, body, raw_size, created_at, accessed_at) '
            'VALUES (?, ?, ?, ?, ?)',
            (str(key), body, raw_size, now, now))
        return len(body)

    def has(self, key):
        row = self._conn().execute('SELECT 1 FROM cache WHERE key=?', (str(key),)).fetchone()
        return row is not None

    def delete(self, key):
        cur = self._conn().execute('DELETE FROM cache WHERE key=?', (str(key),))
        return cur.rowcount

    # ---- 批量迁移 / 清理 -------------------------------------------------
    def migrate_json_dir(self, directory, delete=False, limit=None,
                         progress=None, batch_size=200):
        """把目录里的 `*.json` 逐个导入（文件名即 key，与旧缓存算法一致）。

        返回 `{'seen','imported','skipped','deleted','bytes_read'}`。
        只有 `delete=True` 才会删除**成功导入**的文件；坏文件保持原样。
        """
        if not os.path.isdir(directory):
            return {'seen': 0, 'imported': 0, 'skipped': 0, 'deleted': 0, 'bytes_read': 0}
        names = sorted(n for n in os.listdir(directory) if n.endswith('.json'))
        if limit:
            names = names[:int(limit)]
        stats = {'seen': len(names), 'imported': 0, 'skipped': 0,
                 'deleted': 0, 'bytes_read': 0}
        conn = self._conn()
        batch = []
        delete_paths = []
        for i, name in enumerate(names, 1):
            path = os.path.join(directory, name)
            try:
                with open(path, 'rb') as fh:
                    raw = fh.read()
                obj = json.loads(raw.decode('utf-8-sig'))
                body, raw_size = self._encode(obj)
                now = time.time()
                batch.append((name[:-5], body, raw_size, now, now))
                delete_paths.append(path)
                stats['bytes_read'] += len(raw)
            except (OSError, ValueError, UnicodeDecodeError):
                stats['skipped'] += 1
                continue
            if len(batch) >= batch_size:
                self._flush(conn, batch)
                stats['imported'] += len(batch)
                if delete:
                    stats['deleted'] += _delete_all(delete_paths)
                batch, delete_paths = [], []
            if progress and i % 1000 == 0:
                progress(i, len(names), stats)
        if batch:
            self._flush(conn, batch)
            stats['imported'] += len(batch)
            if delete:
                stats['deleted'] += _delete_all(delete_paths)
        return stats

    @staticmethod
    def _flush(conn, batch):
        conn.execute('BEGIN IMMEDIATE')
        try:
            conn.executemany(
                'INSERT OR REPLACE INTO cache(key, body, raw_size, created_at, accessed_at) '
                'VALUES (?, ?, ?, ?, ?)', batch)
            conn.execute('COMMIT')
        except Exception:
            conn.execute('ROLLBACK')
            raise

    def purge_legacy(self, directory, limit=None, commit=False):
        """删除「DB 里已经有同 key」的旧 JSON 文件。

        与 `migrate_json_dir(delete=True)` 的区别：这里**不重新解析**，只按文件名
        去 DB 查 key；适合「已经全量迁移完、只想清掉旧文件」的收尾。默认只统计。
        """
        if not os.path.isdir(directory):
            return {'seen': 0, 'in_db': 0, 'removed': 0, 'missing': 0}
        names = sorted(n for n in os.listdir(directory) if n.endswith('.json'))
        if limit:
            names = names[:int(limit)]
        stats = {'seen': len(names), 'in_db': 0, 'removed': 0, 'missing': 0}
        conn = self._conn()
        for name in names:
            key = name[:-5]
            if conn.execute('SELECT 1 FROM cache WHERE key=?', (key,)).fetchone() is None:
                stats['missing'] += 1
                continue
            stats['in_db'] += 1
            if commit:
                try:
                    os.remove(os.path.join(directory, name))
                    stats['removed'] += 1
                except OSError:
                    pass
        return stats

    def prune(self, days, commit=False):
        """删除「最近 `days` 天没用过」的条目。默认只统计，不删。"""
        cutoff = time.time() - max(0, float(days)) * 86400
        conn = self._conn()
        row = conn.execute(
            'SELECT COUNT(*), COALESCE(SUM(raw_size),0) FROM cache WHERE accessed_at < ?',
            (cutoff,)).fetchone()
        n, raw = int(row[0] or 0), int(row[1] or 0)
        if commit and n:
            conn.execute('DELETE FROM cache WHERE accessed_at < ?', (cutoff,))
        return {'days': float(days), 'count': n, 'raw_bytes': raw, 'deleted': bool(commit)}

    def vacuum(self):
        self._conn().execute('VACUUM')

    def stats(self):
        conn = self._conn()
        row = conn.execute(
            'SELECT COUNT(*), COALESCE(SUM(raw_size),0), COALESCE(SUM(LENGTH(body)),0), '
            'MIN(accessed_at), MAX(accessed_at) FROM cache').fetchone()
        n, raw, packed, oldest, newest = row
        db_bytes = os.path.getsize(self.path) if os.path.exists(self.path) else 0
        return {'path': self.path, 'entries': int(n or 0),
                'raw_bytes': int(raw or 0), 'packed_bytes': int(packed or 0),
                'db_bytes': int(db_bytes), 'oldest_accessed': oldest,
                'newest_accessed': newest}

    def keys(self):
        return [r[0] for r in self._conn().execute('SELECT key FROM cache')]


# ============================================================================
# CLI
# ============================================================================
def _fmt_bytes(n):
    n = float(n or 0)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return '%.1f %s' % (n, unit)
        n /= 1024.0


def main(argv=None):
    import argparse
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths as WSP  # noqa: E402

    ap = argparse.ArgumentParser(description='高频网络缓存（SQLite）')
    ap.add_argument('--db', default=os.path.join(WSP.DATA_IMMERSION, 'cache.sqlite3'),
                    help='库路径（默认 data/immersion/cache.sqlite3）')
    sub = ap.add_subparsers(dest='cmd', required=True)

    sub.add_parser('stats', help='条数 / 原始体积 / 压缩后体积 / 库文件大小')

    p = sub.add_parser('migrate', help='把 data/immersion/cache/*.json 导入 SQLite')
    p.add_argument('--dir', default=os.path.join(WSP.DATA_IMMERSION, 'cache'),
                   help='旧 JSON 目录')
    p.add_argument('--delete-legacy', action='store_true',
                   help='导入成功后删除旧 JSON（默认保留）')
    p.add_argument('--limit', type=int, help='只导入前 N 个（试跑用）')

    p = sub.add_parser('purge-legacy',
                       help='删除 DB 里已有同 key 的旧 JSON（默认只统计）')
    p.add_argument('--dir', default=os.path.join(WSP.DATA_IMMERSION, 'cache'),
                   help='旧 JSON 目录')
    p.add_argument('--commit', action='store_true', help='真删；不加只打印将删多少')
    p.add_argument('--limit', type=int, help='只处理前 N 个（试跑用）')

    p = sub.add_parser('prune', help='按最近访问时间清理（默认只统计）')
    p.add_argument('--days', type=float, default=180.0, help='保留最近 N 天（默认 180）')
    p.add_argument('--commit', action='store_true', help='真删；不加只打印将删多少')

    sub.add_parser('vacuum', help='压缩库文件（VACUUM）')

    a = ap.parse_args(argv)
    store = CacheStore(a.db)

    if a.cmd == 'stats':
        s = store.stats()
        print('库文件      %s' % s['path'])
        print('条目        %d' % s['entries'])
        print('原始体积    %s' % _fmt_bytes(s['raw_bytes']))
        print('压缩后正文  %s' % _fmt_bytes(s['packed_bytes']))
        print('库文件大小  %s' % _fmt_bytes(s['db_bytes']))
        if s['entries']:
            print('最近访问    %s' % time.strftime(
                '%Y-%m-%d %H:%M', time.localtime(s['newest_accessed'])))
        return 0

    if a.cmd == 'migrate':
        def progress(i, total, st):
            print('  … %d/%d（已导入 %d，跳过 %d）'
                  % (i, total, st['imported'], st['skipped']), file=sys.stderr)
        st = store.migrate_json_dir(a.dir, delete=a.delete_legacy, limit=a.limit,
                                    progress=progress)
        print('扫描 %d 个 JSON' % st['seen'])
        print('导入 %d，跳过 %d（坏文件/读不了）' % (st['imported'], st['skipped']))
        print('读取 %s' % _fmt_bytes(st['bytes_read']))
        if a.delete_legacy:
            print('已删除旧 JSON %d 个' % st['deleted'])
        store.vacuum()
        print('迁移后库大小 %s' % _fmt_bytes(os.path.getsize(store.path)))
        return 0

    if a.cmd == 'purge-legacy':
        r = store.purge_legacy(a.dir, limit=a.limit, commit=a.commit)
        print('扫描 %d 个旧 JSON' % r['seen'])
        print('DB 已有同 key %d 个，DB 里没有 %d 个' % (r['in_db'], r['missing']))
        if a.commit:
            print('已删除 %d 个（DB 里没有的保留）' % r['removed'])
        elif r['in_db']:
            print('演练：加 --commit 才真删这 %d 个。' % r['in_db'])
        return 0

    if a.cmd == 'prune':
        r = store.prune(a.days, commit=a.commit)
        print('最近 %.0f 天未访问：%d 条 / %s'
              % (r['days'], r['count'], _fmt_bytes(r['raw_bytes'])))
        if a.commit:
            print('已删除。')
            store.vacuum()
        elif r['count']:
            print('演练：加 --commit 才真删。')
        return 0

    if a.cmd == 'vacuum':
        before = os.path.getsize(store.path) if os.path.exists(store.path) else 0
        store.vacuum()
        after = os.path.getsize(store.path) if os.path.exists(store.path) else 0
        print('VACUUM 完成：%s → %s' % (_fmt_bytes(before), _fmt_bytes(after)))
        return 0
    return 2


if __name__ == '__main__':
    import sys
    sys.exit(main())
