# -*- coding: utf-8 -*-
"""回归测试：高频网络缓存的 SQLite 后端（cache_store.py）。

挡四件事：
1. put/get 往返（含日文、嵌套结构），正文确实被 zlib 压过；
2. 旧 JSON 迁移：坏文件跳过、成功文件可删、迁移后键与旧文件名一致；
3. prune 默认只统计、`commit=True` 才真删；
4. 库不存在时不会在 import 阶段创建（惰性建库是 immersion_api 的约定）。

纯离线：只写临时目录，不连网、不碰 Anki。
"""
import json
import os
import shutil
import sys
import time
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CODE = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_CODE, 'common'))
import textio  # noqa: E402,F401  UTF-8 stdio 唯一入口
import cache_store as CS  # noqa: E402
import paths as WSP  # noqa: E402


class CacheStoreTest(unittest.TestCase):
    def setUp(self):
        # 不用 tempfile.mkdtemp：它建的目录是 0700，沙箱受限令牌下写不进去。
        self.dir = os.path.join(WSP.TEMP, 'cache_store_test_%d' % os.getpid())
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir, exist_ok=True)
        self.db = os.path.join(self.dir, 'cache.sqlite3')
        self.store = CS.CacheStore(self.db)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_roundtrip_compresses_body(self):
        obj = {'q': '徹夜',
               'sentences': [{'jp': '徹夜で勉強した。' * 40, 'cn': '熬夜学习了。' * 40}]}
        self.assertIsNone(self.store.get('k1'))
        packed = self.store.put('k1', obj)
        self.assertEqual(self.store.get('k1'), obj)
        raw = len(json.dumps(obj, ensure_ascii=False,
                             separators=(',', ':')).encode('utf-8'))
        self.assertLess(packed, raw)
        self.assertTrue(self.store.has('k1'))
        self.assertEqual(self.store.delete('k1'), 1)
        self.assertIsNone(self.store.get('k1'))

    def test_migrate_json_dir_skips_bad_and_deletes_only_good(self):
        for i, obj in enumerate(({'n': 1}, {'n': 2}, {'n': 3})):
            with open(os.path.join(self.dir, 'key%d.json' % i), 'w', encoding='utf-8') as fh:
                json.dump(obj, fh, ensure_ascii=False)
        with open(os.path.join(self.dir, 'broken.json'), 'w', encoding='utf-8') as fh:
            fh.write('{not json')
        st = self.store.migrate_json_dir(self.dir, delete=True)
        self.assertEqual(st['seen'], 4)
        self.assertEqual(st['imported'], 3)
        self.assertEqual(st['skipped'], 1)
        self.assertEqual(st['deleted'], 3)
        self.assertEqual(self.store.get('key0'), {'n': 1})
        self.assertEqual(self.store.get('key2'), {'n': 3})
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'broken.json')))
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'key0.json')))

    def test_purge_legacy_only_removes_keys_already_in_db(self):
        for key in ('key0', 'key1'):
            with open(os.path.join(self.dir, key + '.json'), 'w', encoding='utf-8') as fh:
                json.dump({'k': key}, fh)
        self.store.put('key0', {'k': 'key0'})
        dry = self.store.purge_legacy(self.dir)
        self.assertEqual(dry['in_db'], 1)
        self.assertEqual(dry['removed'], 0)
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'key0.json')))
        done = self.store.purge_legacy(self.dir, commit=True)
        self.assertEqual(done['removed'], 1)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'key0.json')))
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'key1.json')))

    def test_prune_is_dry_run_by_default(self):
        self.store.put('old', {'x': 1})
        self.store.put('new', {'x': 2})
        old = time.time() - 400 * 86400
        conn = self.store._conn()
        conn.execute('UPDATE cache SET accessed_at=? WHERE key=?', (old, 'old'))
        dry = self.store.prune(180)
        self.assertEqual(dry['count'], 1)
        self.assertFalse(dry['deleted'])
        self.assertTrue(self.store.has('old'))
        done = self.store.prune(180, commit=True)
        self.assertTrue(done['deleted'])
        self.assertFalse(self.store.has('old'))
        self.assertTrue(self.store.has('new'))

    def test_stats(self):
        self.store.put('a', {'x': 'あ' * 100})
        s = self.store.stats()
        self.assertEqual(s['entries'], 1)
        self.assertGreater(s['raw_bytes'], 0)
        self.assertGreater(s['db_bytes'], 0)

    def test_lazy_import_does_not_create_db(self):
        path = os.path.join(self.dir, 'never.sqlite3')
        store = CS.CacheStore(path)
        self.assertFalse(os.path.exists(path))
        self.assertEqual(store.stats()['entries'], 0)   # 真用到才建
        self.assertTrue(os.path.exists(path))


if __name__ == '__main__':
    unittest.main(verbosity=2)
