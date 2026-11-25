# -*- coding: utf-8 -*-
"""回归测试：同一个词的「汉字表记」与「假名表记」不能互相冒充成生词。

同一个 bug 的两个出口：
1. ``jp_tok.Vocabulary.match()`` 只认第一个命中的词形键。Sudachi 把 ``いる``
   归一成 ``居る``，素材池里的 ``居る``(未学) 会挡住 core6000 里的 ``いる``(已学)，
   于是词汇覆盖率被系统性低估（实测 31 部作品平均低约 6 个点）。
2. ``subtitle_new_words.build_records()`` 只拿命中的那条卡判定已学/未学，
   字幕写 ``居る`` 时会把它当新词再推荐一次，尽管 ``いる`` 早就学过。

同时守住反方向：**不是同一个词**（读音不相交）不能互相顶替，
否则 ``かえる`` → 帰る/変える 这类同音词会互相冒充，覆盖率被虚高。

跑法（全离线，不碰 Anki）：
  & $PY code\\tests\\test_word_twin_shadow.py
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'common'))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'tools'))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'analysis', 'vocab_cover'))

import textio                                                   # noqa: E402
import jp_tok                                                   # noqa: E402
import subtitle_new_words as SW                                 # noqa: E402

FAIL = []


def check(name, cond, detail=''):
    print('%s %s%s' % ('  [OK]  ' if cond else '  [FAIL]', name,
                       '' if cond else '  ← %s' % detail))
    if not cond:
        FAIL.append(name)


class FakeM:
    """只提供 ``lookup_keys`` 需要的四个方法，不依赖 Sudachi 分词。"""

    def __init__(self, surface, normalized=None, dictionary=None):
        self._s = surface
        self._n = normalized if normalized is not None else surface
        self._d = dictionary if dictionary is not None else surface

    def surface(self):
        return self._s

    def normalized_form(self):
        return self._n

    def dictionary_form(self):
        return self._d


def word(surface, readings, core=None, jlpt=(), mined=False,
         known=False, mature=False):
    return {'surface': surface, 'readings': list(readings), 'core': core,
            'jlpt': list(jlpt), 'mined': mined,
            'known': known, 'mature': mature}


def _vocab(words):
    return jp_tok.Vocabulary({'words': words})


# ---------------------------------------------------------------- jp_tok 侧
def test_match_prefers_known_twin():
    """假名表记会命中汉字条目，但已学的那条要赢。"""
    v = _vocab({
        'いる': word('いる', ['いる'], core=181, jlpt=['N5'], mined=True,
                     known=True, mature=True),
        '居る': word('居る', ['いる'], mined=True),
    })
    m = FakeM('いる', normalized='居る', dictionary='いる')
    key, bucket, known, mature = v.match(m)
    check('假名表记不被未学的汉字条目挡住', known is True, (key, bucket, known))
    check('命中回落到已学那条的键', key == 'いる', key)
    check('档位按新键算（core6000）', bucket == 'core6000', bucket)
    check('成熟标记跟随已学条目', mature is True, mature)


def test_match_both_unknown_keeps_first():
    """两条都没学过时，保持原来的「先命中的键优先」，不改词形身份。"""
    v = _vocab({'居る': word('居る', ['いる'], mined=True)})
    m = FakeM('いる', normalized='居る', dictionary='いる')
    key, bucket, known, _mature = v.match(m)
    check('都不认识时仍用 normalized_form 那条', key == '居る', key)
    check('仍算未学', known is False, known)
    check('档位不变', bucket == 'mined', bucket)


def test_no_alias_between_different_words():
    """读音不相交的两条不能互相顶替（同音词假命中的反面）。"""
    v = _vocab({
        '公': word('公', ['おおやけ'], mined=True),
        'こう': word('こう', ['こう'], core=100, known=True, mature=True),
    })
    m = FakeM('こう', normalized='公', dictionary='おおやけ')
    key, _bucket, known, _mature = v.match(m)
    check('读音不相交时不换用已学的另一条', known is False, (key, known))
    check('仍保留先命中的键', key == '公', key)


def test_same_word_helper():
    a = word('いる', ['いる'], core=1, known=True)
    b = word('居る', ['いる'], mined=True)
    c = word('要る', ['いる'], mined=True)
    d = word('公', ['おおやけ'], mined=True)
    check('表记不同但读音相同 -> 同一个词', jp_tok.Vocabulary._same_word(a, b))
    check('同音异义词也判为同一个词（表记+读音都交叠）',
          jp_tok.Vocabulary._same_word(b, c))
    check('读音不相交 -> 不是同一个词', not jp_tok.Vocabulary._same_word(a, d))


def test_real_state_end_to_end():
    """用真词表跑一遍 tokenize：``いる`` 必须判成已学。"""
    try:
        v = jp_tok.Vocabulary.load()
    except Exception as exc:                              # pragma: no cover
        print('  [SKIP] 读不到 vocab_state.json：%s' % exc)
        return
    toks = v.tokenize('猫がそこにいる')
    hit = [t for t in toks if t.dictionary == 'いる' or t.surface == 'いる']
    if not hit:
        print('  [SKIP] Sudachi 没切出 いる')
        return
    t = hit[0]
    check('真词表里 いる 被判为已学', t.known is True,
          (t.surface, t.key, t.bucket, t.known))
    check('覆盖率口径下算懂', t.understood_lenient is True, t.bucket)


# ------------------------------------------------------- subtitle_new_words 侧
def _entry(w, reading, typ, deck, note_id):
    return SW.Entry(word=w, reading=reading, pos='名詞', deck=deck, level='',
                    note_id=note_id, card_id=note_id * 10, type=typ, queue=2,
                    due=1, interval=30, factor=2500, reps=5, lapses=0,
                    jiten=1000, meaning='', tags=())


def _index(entries):
    key2words, kana2words = SW._build_keys(entries)
    idx = SW.VocabIndex(entries, key2words, kana2words)
    idx.refresh_cards = lambda ids: len(ids)          # 不连 Anki
    return idx


def test_today_new_skips_known_twin():
    """字幕写 居る、卡组里 いる 已学 —— 不能再推荐成新词。"""
    entries = {'いる': [_entry('いる', 'いる', 2, 'core6000', 1)],
               '居る': [_entry('居る', 'いる', 0, '素材生词', 2)]}
    idx = _index(entries)
    cues = [SW.Cue(index=0, start='00:00:01', text='猫が居る')]
    words, excluded, _f = SW.build_records(cues, idx)
    check('居る 不进今日生词', not [w for w in words if w['word'] == '居る'],
          [w['word'] for w in words])
    check('居る 记为已学', [w['word'] for w in excluded['learned']] == ['居る'],
          excluded)


def test_today_new_keeps_genuine_new_word():
    """真没学过的词仍要照常推荐（别把修复做成过度抑制）。"""
    entries = {'借金': [_entry('借金', 'しゃっきん', 0, '考级词汇', 3)]}
    idx = _index(entries)
    cues = [SW.Cue(index=0, start='00:00:01', text='借金を返す')]
    words, _excluded, _f = SW.build_records(cues, idx)
    check('没学过的词仍是新词', [w['word'] for w in words] == ['借金'],
          [w['word'] for w in words])


def main():
    for fn in (test_match_prefers_known_twin, test_match_both_unknown_keeps_first,
               test_no_alias_between_different_words, test_same_word_helper,
               test_real_state_end_to_end, test_today_new_skips_known_twin,
               test_today_new_keeps_genuine_new_word):
        print(fn.__name__)
        fn()
    print()
    if FAIL:
        print('✗ %d 项失败：%s' % (len(FAIL), FAIL))
        return 1
    print('✓ 全部通过')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
