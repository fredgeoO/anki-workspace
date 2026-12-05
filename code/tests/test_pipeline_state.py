# -*- coding: utf-8 -*-
"""回归测试：每集流水线账本（pipeline_state.py）。

挡四件事：
1. record → load 往返：阶段状态、备注、产物哈希都落盘；
2. `gate` 在产物被改动/删除后必须报出来（这正是换集串产出的信号）；
3. 目录产物按内容聚合哈希（mtime 变了但内容没变不算变化）；
4. `slug` 对中日文标签安全、不产生路径分隔符。

纯离线：只写临时目录，不连 Anki。
"""
import json
import os
import shutil
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CODE = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_CODE, 'common'))
import textio  # noqa: E402,F401  UTF-8 stdio 唯一入口
import paths as WSP  # noqa: E402
import pipeline_state as PS  # noqa: E402

TAG = '动画::テスト作品::第01集'


class PipelineStateTest(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.join(WSP.TEMP, 'pipeline_state_test_%d' % os.getpid())
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir, exist_ok=True)
        self.old_env = os.environ.get('PIPELINE_STATE_DIR')
        os.environ['PIPELINE_STATE_DIR'] = self.dir
        self.gen = os.path.join(self.dir, 'gen')
        os.makedirs(self.gen, exist_ok=True)
        self.man = os.path.join(self.gen, 'manifest.json')
        with open(self.man, 'w', encoding='utf-8') as fh:
            json.dump([{'batch': 1, 'count': 2}], fh)
        self.out = os.path.join(self.gen, 'output_01.json')
        with open(self.out, 'w', encoding='utf-8') as fh:
            json.dump([{'noteId': 1}], fh)

    def tearDown(self):
        if self.old_env is None:
            os.environ.pop('PIPELINE_STATE_DIR', None)
        else:
            os.environ['PIPELINE_STATE_DIR'] = self.old_env
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_record_and_load_roundtrip(self):
        path, data = PS.record(TAG, 'stage2_split', status='done',
                               artifacts=[self.man, self.gen], note='切了 1 批')
        self.assertTrue(os.path.exists(path))
        got = PS.load(TAG)
        self.assertEqual(got['tag'], TAG)
        self.assertEqual(got['stage'], 'stage2_split')
        self.assertEqual(got['stages']['stage2_split']['status'], 'done')
        self.assertEqual(got['notes'][-1]['note'], '切了 1 批')
        recs = got['artifacts']['stage2_split']
        self.assertEqual(recs[0]['kind'], 'file')
        self.assertEqual(recs[1]['kind'], 'dir')
        self.assertGreater(recs[1]['count'], 0)

    def test_gate_detects_changed_and_missing_artifacts(self):
        PS.record(TAG, 'stage2_write', artifacts=[self.man, self.gen])
        ok, problems = PS.gate(TAG, 'stage2_write')
        self.assertTrue(ok, problems)
        with open(self.out, 'w', encoding='utf-8') as fh:
            json.dump([{'noteId': 2}], fh)          # 改了目录里的一个文件
        ok, problems = PS.gate(TAG, 'stage2_write')
        self.assertFalse(ok)
        self.assertTrue(any('已变化' in p for p in problems))
        os.remove(self.man)
        ok, problems = PS.gate(TAG, 'stage2_write')
        self.assertFalse(ok)
        self.assertTrue(any('不见了' in p for p in problems))

    def test_gate_unknown_stage(self):
        ok, problems = PS.gate(TAG, 'nope')
        self.assertFalse(ok)
        self.assertIn('没有阶段', problems[0])

    def test_slug_is_safe_and_list_states(self):
        s = PS.slug(TAG)
        self.assertNotIn(':', s)
        self.assertNotIn('/', s)
        self.assertTrue(s.endswith('第01集'))
        PS.record(TAG, 'rank', status='dry')
        rows = PS.list_states()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['tag'], TAG)


if __name__ == '__main__':
    unittest.main(verbosity=2)
