# -*- coding: utf-8 -*-
r"""来源例句卡 ↔ 衍生生词卡 的 `Sentence HTML` 级联校验。

背景
----
阶段 4（`mine.py write`）按规则**原样沿用来源例句卡的 `Sentence HTML`**（阶段 4 不重做
振假名）。如果来源卡的振假名后来被修正，已经建好的生词卡不会自动跟着变 ——
[bug-notes](../docs/troubleshooting/bug-notes.md) 里「飯食わして / 食 标成 た」就是这类残留。

本工具做一件确定的事：把来源例句卡（`2-例句`）的 `Sentence` → `Sentence HTML` 建索引，
再逐张检查素材生词卡的 `Sentence` 是否能对上、HTML 是否与来源一致。

* 默认**只读**：列出「生词卡 HTML 与来源卡不一致」的条目，退出码 1。
* `--fix`：只演练，打印将改哪几张、改成什么。
* `--fix --commit`：走 `writeback.write_fields` 写回 `Sentence HTML`（备份 + 全量回读）。
  只有「来源卡对同一句只有一个 HTML 版本」时才修；多个版本（人工改过不同卡）一律只报告，
  因为工具无法替用户判断哪一版是对的。

用法::

    python code/cli.py derived check
    python code/cli.py derived check --tag "动画::<作品>::<季>::第NN集" --json
    python code/cli.py derived check --mined-tag "素材生词::<来源>" --json
    python code/cli.py derived check --fix              # 演练修补
    python code/cli.py derived check --fix --commit     # 真写（写前备份、写后回读）

**不碰**调度列、不改 `Sentence` 原文、不改 `AINote`；只可能写 `Sentence HTML` 一个字段。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'common'))
import anki_api as AK  # noqa: E402
import jp_text as JT  # noqa: E402
import textio  # noqa: E402
import writeback as WB  # noqa: E402

SOURCE_DECK = '0-日本语学习::2-例句'
MINED_DECK = '0-日本语学习::0-词汇::0-素材生词'


def _field(note, name):
    f = (note.get('fields') or {}).get(name) or {}
    return (f.get('value') if isinstance(f, dict) else f) or ''


def rows_from_notes(notes):
    """AnkiConnect notesInfo → 本工具用的扁平行。"""
    out = []
    for n in notes:
        out.append({'noteId': int(n['noteId']),
                    'word': _field(n, 'Word'),
                    'sentence': _field(n, 'Sentence'),
                    'html': _field(n, 'Sentence HTML'),
                    'tags': list(n.get('tags') or [])})
    return out


def build_source_index(rows):
    """`{dupkey: {'htmls': set, 'ids': [noteId]}}`；空句子/空 HTML 不进索引。"""
    idx = {}
    for r in rows:
        key = JT.dupkey(r.get('sentence') or '')
        html = (r.get('html') or '').strip()
        if not key or not html:
            continue
        rec = idx.setdefault(key, {'htmls': set(), 'ids': []})
        rec['htmls'].add(html)
        rec['ids'].append(int(r['noteId']))
    return idx


def find_mismatches(source_index, mined_rows):
    """逐张生词卡比对；返回需要关注的行。

    只有「生词卡的 Sentence 在来源索引里能找到」时才比较 HTML。找不到来源的卡
    （来源卡被删、或句子被人工改过）不在这里报 —— 那是另一类问题，避免噪声。
    """
    out = []
    for r in mined_rows:
        key = JT.dupkey(r.get('sentence') or '')
        if not key or key not in source_index:
            continue
        src = source_index[key]
        html = (r.get('html') or '').strip()
        if html in src['htmls']:
            continue
        out.append({'noteId': int(r['noteId']), 'word': r.get('word') or '',
                    'sentence': r.get('sentence') or '',
                    'current_html': html,
                    'source_ids': list(src['ids']),
                    'source_htmls': sorted(src['htmls']),
                    'fixable': len(src['htmls']) == 1})
    return out


def _query(deck, tag=None):
    q = 'deck:"%s"' % deck
    if tag:
        q += ' tag:"%s"' % tag
    return q


def collect(source_deck, mined_deck, source_tag=None, mined_tag=None):
    source_ids = AK.find_notes(_query(source_deck, source_tag))
    mined_ids = AK.find_notes(_query(mined_deck, mined_tag))
    source = rows_from_notes(AK.notes_info(source_ids)) if source_ids else []
    mined = rows_from_notes(AK.notes_info(mined_ids)) if mined_ids else []
    return source, mined


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog='derived',
        description='来源例句卡 ↔ 衍生生词卡 Sentence HTML 级联校验（只读；--commit 才写）')
    ap.add_argument('action', nargs='?', default='check', choices=('check',),
                    help='目前只有 check')
    ap.add_argument('--tag', dest='source_tag',
                    help='只看来源卡带这个标签的（如 动画::<作品>::<季>::第NN集）')
    ap.add_argument('--mined-tag',
                    help='只看生词卡带这个标签的（如 素材生词::<来源>；生词卡不挂集标签）')
    ap.add_argument('--source-deck', default=SOURCE_DECK)
    ap.add_argument('--mined-deck', default=MINED_DECK)
    ap.add_argument('--fix', action='store_true', help='演练修补（仍不写库）')
    ap.add_argument('--commit', action='store_true', help='与 --fix 合用：真写 Sentence HTML')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)

    source, mined = collect(a.source_deck, a.mined_deck,
                            source_tag=a.source_tag, mined_tag=a.mined_tag)
    idx = build_source_index(source)
    bad = find_mismatches(idx, mined)

    if a.json:
        print(json.dumps({'sourceCount': len(source), 'minedCount': len(mined),
                          'mismatches': bad}, ensure_ascii=False, indent=1))
    else:
        print('来源卡 %d 张 ｜ 生词卡 %d 张 ｜ HTML 不一致 %d 张'
              % (len(source), len(mined), len(bad)))
        for r in bad[:50]:
            print('  ✗ %-12s noteId %s  ← 来源 %s%s'
                  % (r['word'] or '?', r['noteId'],
                     ','.join(str(i) for i in r['source_ids'][:3])
                     + ('…' if len(r['source_ids']) > 3 else ''),
                     '' if r['fixable'] else '（来源有多个 HTML 版本，只报告）'))

    fixable = [r for r in bad if r['fixable']]
    if not a.fix:
        if bad:
            print('\n只看报告。修补演练：--fix；真写：--fix --commit')
            return 1
        return 0

    print('\n可修补 %d 张（来源只有一个 HTML 版本）；不可修补 %d 张'
          % (len(fixable), len(bad) - len(fixable)))
    for r in fixable[:20]:
        print('  → %-12s noteId %s' % (r['word'] or '?', r['noteId']))
    if not a.commit:
        print('演练结束，未写任何数据。确认无误后加 --commit。')
        return 1 if bad else 0

    want = {r['noteId']: {'Sentence HTML': r['source_htmls'][0]} for r in fixable}
    if not want:
        print('没有可自动修补的条目。')
        return 1
    rep = WB.write_fields(want, commit=True, label='derived-html')
    print('写入：应写 %d 张，回读一致 %d 张'
          % (len(want), len(want) - len(rep['bad'])))
    if rep['backup']:
        print('  旧值备份：%s' % rep['backup'])
    if rep['bad']:
        print('  ✗ 回读不一致：%s' % list(rep['bad'].items())[:10])
        return 1
    return 0 if len(fixable) == len(bad) else 1


if __name__ == '__main__':
    sys.exit(main())
