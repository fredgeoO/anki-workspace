# -*- coding: utf-8 -*-
"""回归测试：来源卡 ↔ 衍生生词卡的 Sentence HTML 级联判定。

只测纯函数（build_source_index / find_mismatches），不连 Anki：
1. 同一句在来源卡有多张、HTML 相同时，能对上；
2. 生词卡 HTML 与来源不一致 → 报出且 fixable；
3. 来源对同一句有多个 HTML 版本 → 报出但不可自动修（fixable=False）；
4. 生词卡句子在来源索引里找不到 → 不报（来源卡被删/人工改句是另一类问题）。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CODE = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_CODE, 'common'))
sys.path.insert(0, os.path.join(_CODE, 'tools'))
import textio  # noqa: E402,F401  UTF-8 stdio 唯一入口
import check_derived as CD  # noqa: E402

SRC = '<ruby>食<rt>く</rt></ruby>わして'
BAD = '<ruby>食<rt>た</rt></ruby>わして'
OTHER = '<ruby>食<rt>しょく</rt></ruby>わして'


class CheckDerivedTest(unittest.TestCase):
    def test_source_index_groups_by_sentence(self):
        rows = [{'noteId': 1, 'sentence': '飯を食わして', 'html': SRC},
                {'noteId': 2, 'sentence': '飯を食わして', 'html': SRC},
                {'noteId': 3, 'sentence': '別の文', 'html': OTHER}]
        idx = CD.build_source_index(rows)
        self.assertEqual(len(idx), 2)
        rec = idx[list(idx)[0]]
        self.assertEqual(len(rec['ids']), 2)

    def test_mismatch_is_fixable_when_source_has_one_version(self):
        idx = CD.build_source_index([{'noteId': 1, 'sentence': '飯を食わして', 'html': SRC}])
        bad = CD.find_mismatches(idx, [{'noteId': 9, 'word': '食わして',
                                        'sentence': '飯を食わして', 'html': BAD}])
        self.assertEqual(len(bad), 1)
        self.assertTrue(bad[0]['fixable'])
        self.assertEqual(bad[0]['source_ids'], [1])

    def test_multiple_source_versions_are_not_fixable(self):
        idx = CD.build_source_index([
            {'noteId': 1, 'sentence': '飯を食わして', 'html': SRC},
            {'noteId': 2, 'sentence': '飯を食わして', 'html': OTHER},
        ])
        bad = CD.find_mismatches(idx, [{'noteId': 9, 'word': '食わして',
                                        'sentence': '飯を食わして', 'html': BAD}])
        self.assertEqual(len(bad), 1)
        self.assertFalse(bad[0]['fixable'])

    def test_unknown_sentence_is_not_reported(self):
        idx = CD.build_source_index([{'noteId': 1, 'sentence': '飯を食わして', 'html': SRC}])
        bad = CD.find_mismatches(idx, [{'noteId': 9, 'word': 'x',
                                        'sentence': '来源里没有这句', 'html': BAD}])
        self.assertEqual(bad, [])

    def test_matching_html_is_not_reported(self):
        idx = CD.build_source_index([{'noteId': 1, 'sentence': '飯を食わして', 'html': SRC}])
        bad = CD.find_mismatches(idx, [{'noteId': 9, 'word': '食わして',
                                        'sentence': '飯を食わして', 'html': SRC}])
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
