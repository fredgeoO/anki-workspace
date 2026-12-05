# -*- coding: utf-8 -*-
"""回归测试：`data/anki_addon/jiten_reorder`（新卡按 JitenAnimeRank 排位置）

挡的事：
1. 批量读把 `cards join notes` 的字段切错格（`\\x1f` 分隔、字段名→下标映射）。
2. 批量写`executemany` 不可用时不退兜底（会静默一张都不改）。
3. 「只改不一致的卡」被破坏（每次启动都重写 2 万张卡 = Anki 启动卡死）。
4. 撤销（due_backup.json）写不回原值。

假 aqt / 假 col，不碰真收藏、不写 data/：
  & $PY code\\tests\\test_jiten_reorder_addon.py
"""
import importlib.util
import os
import sys
import types

_HERE = os.path.dirname(os.path.abspath(__file__))
_WS = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'common'))
import textio  # noqa: E402,F401  （只为把 stdio 切 UTF-8）
ADDON = os.path.join(_WS, 'data', 'anki_addon', 'jiten_reorder', '__init__.py')

FAIL = []


def check(name, cond, detail=''):
    print('%s %s%s' % ('  [OK]  ' if cond else '  [FAIL]', name,
                       '' if cond else '  ← %s' % detail))
    if not cond:
        FAIL.append(name)


# ---- 假 aqt（插件在 import 时就会注册菜单/钩子） ----
_mw = types.SimpleNamespace(
    col=None,
    form=types.SimpleNamespace(menuTools=types.SimpleNamespace(addAction=lambda a: None)),
    reset=lambda: None,
    addonManager=types.SimpleNamespace(getConfig=lambda n: None))
_aqt = types.ModuleType('aqt')
_aqt.mw = _mw
_aqt.gui_hooks = types.SimpleNamespace(profile_did_open=[])
_qt = types.ModuleType('aqt.qt')
_qt.QAction = lambda *a, **k: types.SimpleNamespace(
    triggered=types.SimpleNamespace(connect=lambda f: None))
_utils = types.ModuleType('aqt.utils')
_utils.showInfo = lambda *a, **k: None
_aqt.qt = _qt
_aqt.utils = _utils
sys.modules.update({'aqt': _aqt, 'aqt.qt': _qt, 'aqt.utils': _utils})

_spec = importlib.util.spec_from_file_location('jiten_reorder_under_test', ADDON)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

SEP = '\x1f'
FIELDS_JV = ['Index', 'JitenAnimeRank', 'JitenGlobalRank', 'Word']
FIELDS_EG = ['NoteID', 'JitenAnimeRank', 'JitenGlobalRank', 'VocabKanji']
CARDS = {}
NOTES = {}


class FakeCard(object):
    def __init__(self, cid, nid, due):
        self.id = cid
        self.nid = nid
        self.due = due

    def note(self):
        return FakeNote(self.nid)


class FakeNote(object):
    def __init__(self, nid):
        self.nid = nid
        mid, flds = NOTES[nid]
        self._names = FIELDS_JV if mid == 'JV' else FIELDS_EG
        self.fields = flds.split(SEP)

    def __getitem__(self, key):
        if isinstance(key, int):
            return self.fields[key]
        return self.fields[self._names.index(key)]


class FakeDB(object):
    def __init__(self):
        self.fail_executemany = False
        self.commits = 0
        self.all_calls = 0

    def all(self, sql, *args):
        self.all_calls += 1
        rows = []
        for cid in args:
            c = CARDS.get(cid)
            if not c:
                continue
            mid, flds = NOTES[c['nid']]
            rows.append((cid, c['due'], mid, flds))
        return rows

    def executemany(self, sql, pairs):
        if self.fail_executemany:
            raise RuntimeError('executemany unavailable')
        for pos, cid in pairs:
            CARDS[cid]['due'] = pos

    def execute(self, sql, *args):
        if sql.strip().startswith('update cards set due'):
            pos, cid = args
            CARDS[cid]['due'] = pos

    def commit(self):
        self.commits += 1


class FakeCol(object):
    def __init__(self, decks, models):
        self.db = FakeDB()
        self._decks = decks
        self._models = models
        self.updated = 0
        self.decks = types.SimpleNamespace(by_name=self._by_name)
        self.models = types.SimpleNamespace(
            get=lambda mid: {'flds': [{'name': n} for n in self._models[mid]]})

    def _by_name(self, name):
        return {'id': self._decks[name]} if name in self._decks else None

    def find_cards(self, q):
        did = int(q.split('did:')[1].split()[0])
        return [cid for cid, c in CARDS.items()
                if c['did'] == did and c['type'] == 0]

    def get_card(self, cid):
        c = CARDS[cid]
        return FakeCard(cid, c['nid'], c['due'])

    def update_card(self, card):
        self.updated += 1
        CARDS[card.id]['due'] = card.due


def build():
    global CARDS, NOTES
    decks = {'D素材': 1, 'D高频': 2, 'D考级': 3}
    CARDS, NOTES = {}, {}
    rows = [
        ('D素材', 101, 'JV', '000011', 'ゴンドラ'),
        ('D素材', 102, 'JV', '18029', 'わずか'),
        ('D高频', 201, 'JV', '000604', '人数'),
        ('D高频', 202, 'JV', '999999', '無理やり'),
        ('D考级', 301, 'EG', '000871', '課長'),
        ('D考级', 302, 'EG', '', '掴む'),          # 空 JAR → 999999
    ]
    for i, (deck, nid, mid, raw, word) in enumerate(rows):
        names = FIELDS_JV if mid == 'JV' else FIELDS_EG
        vals = [''] * len(names)
        vals[names.index('JitenAnimeRank')] = raw
        vals[names.index('Word' if mid == 'JV' else 'VocabKanji')] = word
        NOTES[nid] = (mid, SEP.join(vals))
        CARDS[9000 + i] = {'nid': nid, 'did': decks[deck],
                           'due': -99984 + i, 'type': 0}
    return FakeCol(decks, {'JV': FIELDS_JV, 'EG': FIELDS_EG})


EXPECT = {9000: 11, 9001: 18029, 9002: 604, 9003: 999999, 9004: 871, 9005: 999999}
CFG = {'decks': ['D素材', 'D高频', 'D考级', 'D不存在'], 'field': 'JitenAnimeRank'}


def main():
    tmp = os.path.join(_WS, 'temp')
    if not os.path.isdir(tmp):
        os.makedirs(tmp)
    bk = os.path.join(tmp, 'test_jiten_reorder_due_backup.json')
    if os.path.exists(bk):
        os.remove(bk)
    mod._backup_path = lambda: bk

    # 1) 批量路径：三个牌组都按 JAR 落位
    col = build()
    st = mod.reorder_fast(col, CFG)
    check('批量读覆盖三个牌组', st['total'] == 6, st['total'])
    check('批量写全部落位', st['changed'] == 6, st['changed'])
    check('不存在的牌组被报告', st['missing_decks'] == ['D不存在'], st['missing_decks'])
    bad = [(cid, CARDS[cid]['due'], pos) for cid, pos in EXPECT.items()
           if CARDS[cid]['due'] != pos]
    check('位置 = JAR 数字', not bad, bad)
    check('空 JAR 落到 999999', CARDS[9005]['due'] == 999999, CARDS[9005]['due'])
    check('词形切片正确', st['samples'][0][0] == 'ゴンドラ', st['samples'][:1])

    # 2) 幂等：第二次一条都不改、一次都不提交
    st2 = mod.reorder_fast(col, CFG)
    check('第二次零改动', st2['changed'] == 0, st2['changed'])
    check('没改动就不 commit', col.db.commits == 1, col.db.commits)

    # 3) executemany 不可用 → 批量报失败、逐张路径接手
    col = build()
    col.db.fail_executemany = True
    st3 = mod.reorder_fast(col, CFG)
    check('批量写失败被识别', st3['failed'] == 6, st3['failed'])
    st4 = mod.reorder_slow(col, CFG)
    check('逐张兜底全部落位', st4['changed'] == 6, st4['changed'])
    bad = [(cid, CARDS[cid]['due'], pos) for cid, pos in EXPECT.items()
           if CARDS[cid]['due'] != pos]
    check('兜底后位置仍 = JAR', not bad, bad)

    # 4) 字段不存在 → 一律 999999，不崩
    col = build()
    st5 = mod.reorder_fast(col, dict(CFG, field='NoSuchField'))
    check('字段缺失不崩且全 999999',
          st5['changed'] == 6 and all(CARDS[c]['due'] == 999999 for c in EXPECT), st5)

    # 5) 备份 + 撤销
    col = build()
    before = dict((cid, c['due']) for cid, c in CARDS.items())
    st6 = mod.reorder_fast(col, CFG)
    check('备份写入成功', mod._save_backup(st6['old']) is True and os.path.exists(bk))
    _mw.col = col
    res = mod.undo(verbose=False)
    check('撤销写回全部旧值', res == {'restored': 6, 'failed': 0}, res)
    back = [(cid, CARDS[cid]['due'], due) for cid, due in before.items()
            if CARDS[cid]['due'] != due]
    check('旧位置完全复原', not back, back)
    check('撤销后删掉备份', not os.path.exists(bk))

    print()
    if FAIL:
        print('FAILED %d: %s' % (len(FAIL), ', '.join(FAIL)))
        return 1
    print('ALL OK')
    return 0


if __name__ == '__main__':
    sys.exit(main())
