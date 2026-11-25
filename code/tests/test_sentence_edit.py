# -*- coding: utf-8 -*-
"""`sentence_edit.py`（修改例句：替换 / 排序 / 删除 + 振假名 + 译文 + 配音）的离线回归。

跑法：`& $PY code\tests\test_sentence_edit.py`

**全离线**：不连 Anki、不联网、不调模型（`AK.notes_info` 与 `render_ruby` 都被替换）。
验的是会写坏卡的几件事：
1. 没改的句子逐字回写（原文块 / 旧振假名 / 旧音频都按「句子文本相同」继承）；
2. 排序只改顺序，音频跟着句子走；
3. 新句用「noteId + 文本哈希」的音频名，并且只有它需要重新合成；
4. spec 不合格（空 / 超过两句 / 重复 / 太短 / 缺译文 / 振假名对不上）一律拒绝。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_WS = os.path.dirname(os.path.dirname(_HERE))
for _p in (os.path.join(_WS, 'code', 'execution'),
           os.path.join(_WS, 'code', 'common'),
           os.path.join(_WS, 'code', 'execution', 'core6000')):
    sys.path.insert(0, _p)

import textio                 # noqa: E402  （stdio/文件一律 UTF-8）
import sentence_edit as SE    # noqa: E402

FAILED = []

S1 = 'その間に彼は居なくなっていました。'
S1_RUBY = ('その<ruby>間<rt>かん</rt></ruby>に<ruby>彼<rt>かれ</rt></ruby>は'
           '<ruby>居<rt>い</rt></ruby>なくなっていました。')
S2 = '会社の長期休業制度を利用して、フランスに1年間留学した。'
S2_RUBY = ('<ruby>会社<rt>かいしゃ</rt></ruby>の<ruby>長期<rt>ちょうき</rt></ruby>'
           '<ruby>休業<rt>きゅうぎょう</rt></ruby><ruby>制度<rt>せいど</rt></ruby>を'
           '<ruby>利用<rt>りよう</rt></ruby>して、フランスに1'
           '<ruby>年間<rt>ねんかん</rt></ruby><ruby>留学<rt>りゅうがく</rt></ruby>した。')
A1 = '間-6-sentence-1.mp3'
A2 = 'core6000-1621392136371-sentence-2.mp3'
T1 = '与此同时，他却消失了。'
T2 = '他利用公司的长期休假制度，去法国留学了一年。'


def ok(cond, label):
    print('  [%s] %s' % ('OK' if cond else '!!', label))
    if not cond:
        FAILED.append(label)


def section(title):
    print('== %s ==' % title)


def fake_note(sentence, trans, html, audio, word='間', reading='かん'):
    return [{
        'noteId': 1621392136371,
        'modelName': 'Japanese Vocabulary',
        'fields': {
            'Word': {'value': word},
            'Transliteration': {'value': reading},
            'Meaning': {'value': '期间、中间'},
            'Sentence': {'value': sentence},
            'Sentence HTML': {'value': html},
            'Sentence Translation': {'value': trans},
            'Sentence Audio': {'value': audio},
        },
    }]


STUB_CALLS = []


def stub_render(sentence):
    STUB_CALLS.append(sentence)
    return '<ruby>新<rt>しん</rt></ruby>' + sentence, []


def install():
    SE.AK.notes_info = lambda ids, **kw: fake_note(
        '%s<br><br>%s' % (S1, S2), '%s<br><br>%s' % (T1, T2),
        '%s<br>%s' % (S1_RUBY, S2_RUBY), '[sound:%s][sound:%s]' % (A1, A2))
    SE.render_ruby = stub_render


def test_read():
    section('1. read_card：两句 + 音频按顺序对齐')
    card = SE.read_card(1621392136371)
    ok([s['jp'] for s in card['sentences']] == [S1, S2], '两句按 <br><br> 切开')
    ok([s['cn'] for s in card['sentences']] == [T1, T2], '译文按块对齐')
    ok([s['audio'] for s in card['sentences']] == [A1, A2], '音频按 [sound:] 顺序对齐')
    ok(all(s['rubyOk'] for s in card['sentences']), '两句振假名结构合格')
    ok(SE.show_payload(card)['max'] == 2, 'cap = 2 句')


def test_nop():
    section('2. 原样提交 → 一个字段都不变')
    card = SE.read_card(1621392136371)
    fields, plan = SE.build_fields(card, {'sentences': [
        {'jp': S1, 'cn': T1}, {'jp': S2, 'cn': T2}]})
    ok(fields[SE.F_SENT] == card['fields'][SE.F_SENT], 'Sentence 逐字一致')
    ok(fields[SE.F_HTML] == card['fields'][SE.F_HTML], 'Sentence HTML 逐字一致（不重渲染）')
    ok(fields[SE.F_TRANS] == card['fields'][SE.F_TRANS], '译文逐字一致')
    ok(fields[SE.F_AUDIO] == card['fields'][SE.F_AUDIO], '音频逐字一致')
    ok(all(p['inherited'] for p in plan) and not any(p['needTts'] for p in plan),
       '两句都判为继承、不需要重新配音')


def test_reorder():
    section('3. 调换顺序 → 音频跟着句子走')
    card = SE.read_card(1621392136371)
    fields, plan = SE.build_fields(card, {'sentences': [
        {'jp': S2, 'cn': T2}, {'jp': S1, 'cn': T1}]})
    ok(fields[SE.F_SENT].startswith(S2) and fields[SE.F_SENT].endswith(S1), 'Sentence 顺序翻转')
    ok(fields[SE.F_HTML].startswith(S2_RUBY) and fields[SE.F_HTML].endswith(S1_RUBY),
       'Sentence HTML 顺序翻转（沿用原振假名）')
    ok(fields[SE.F_AUDIO] == '[sound:%s][sound:%s]' % (A2, A1), '音频顺序跟着翻')
    ok(not any(p['needTts'] for p in plan), '排序不触发重新配音')


def test_replace():
    section('4. 换掉第二句 → 新音频名 + 只有它需要合成')
    card = SE.read_card(1621392136371)
    new_jp = '救急センターでは、日曜・祭日、夜間でも急患を受け入れている。'
    fields, plan = SE.build_fields(card, {'sentences': [
        {'jp': S1, 'cn': T1}, {'jp': new_jp, 'cn': '急救中心在夜间也接收急诊病人。'}]})
    know = SE.audio_name(1621392136371, new_jp)
    ok(plan[1]['audio'] == know, '新句音频名 = noteId + 文本哈希：%s' % know)
    ok(know.startswith('sentence-edit-1621392136371-') and know.endswith('.mp3'), '命名空间正确')
    ok(plan[0]['needTts'] is False and plan[1]['needTts'] is True, '只有新句要重新合成')
    ok(fields[SE.F_AUDIO] == '[sound:%s][sound:%s]' % (A1, know), '音频字段 = 旧句 + 新句')
    ok(STUB_CALLS[-1] == new_jp, '新句没给 ruby 时交给 ruby_engine 渲染')
    ok(fields[SE.F_SENT].split('<br><br>')[1] == new_jp, 'Sentence 第二块 = 新句')


def test_delete():
    section('5. 删掉第二句 → 只剩一句 + 只剩它的音频')
    card = SE.read_card(1621392136371)
    fields, _plan = SE.build_fields(card, {'sentences': [{'jp': S1, 'cn': T1}]})
    ok('<br><br>' not in fields[SE.F_SENT], 'Sentence 只有一块')
    ok('<br>' not in fields[SE.F_HTML], 'Sentence HTML 只有一块')
    ok(fields[SE.F_AUDIO] == '[sound:%s]' % A1, '音频字段只剩第一句')
    ok(fields[SE.F_TRANS] == T1, '译文只剩第一句')


def test_spec_errors():
    section('6. 不合格的 spec 一律拒绝')
    card = SE.read_card(1621392136371)

    def rejects(spec, why):
        try:
            SE.build_fields(card, spec)
        except SE.SpecError as exc:
            ok(True, '%s（%s）' % (why, str(exc)[:44]))
            return
        ok(False, '%s 应该被拒绝' % why)

    rejects({'sentences': []}, '空句子数组')
    rejects({'sentences': [{'jp': S1, 'cn': T1}, {'jp': S2, 'cn': T2},
                           {'jp': S1 + '。', 'cn': 'x'}]}, '超过两句')
    rejects({'sentences': [{'jp': S1, 'cn': T1}, {'jp': S1, 'cn': T1}]}, '同一句重复')
    rejects({'sentences': [{'jp': '短', 'cn': '短'}]}, '太短')
    # 卡上原有的句子清空译文 → 继承旧译文（不报错）；只有**新句**缺译文才拒绝。
    rejects({'sentences': [{'jp': '新しい文です。', 'cn': ''}]}, '新句缺译文')
    rejects({'sentences': [{'jp': S1, 'cn': T1,
                            'ruby': '<ruby>別<rt>べつ</rt></ruby>の文'}]}, '给了对不上的振假名')


def test_helpers():
    section('7. 音频名 / 长度口径')
    a = SE.audio_name(1, '同じ文。')
    ok(a == SE.audio_name(1, '同じ文。'), '同文本 → 同名（可复用）')
    ok(a != SE.audio_name(1, '別の文。'), '不同文本 → 不同名')
    ok(SE.audio_name(1, '同じ文。') != SE.audio_name(2, '同じ文。'), '不同卡 → 不同名')


CAND_POOL = [
    # 不含目标词（間）→ 自动挑选应刷掉
    {'jp': 'これは関係のない文です。', 'ruby': '<ruby>関<rt>かん</rt></ruby>係', 'ruby_ok': True},
    # 与第一句一字不差 → 换皮句，应刷掉
    {'jp': S1, 'ruby': S1_RUBY, 'ruby_ok': True},
    # 合格：含「間」、长度进区间、与第一句不像
    {'jp': '彼はその間に何かをしていた。', 'ruby': '<ruby>間<rt>かん</rt></ruby>', 'ruby_ok': True},
    # 振假名结构不合格
    {'jp': '雨が降りそうな空模様だ。', 'ruby': '', 'ruby_ok': False},
]


def test_auto_pick():
    section('8. 自动挑句：与 gen 自动路径同一份规则（面板据此预选中）')
    fake = {'word': '間', 'reading': 'かん', 'sentences': [{'jp': S1}]}
    idx, why = SE.CE.auto_pick_index(CAND_POOL, fake)
    ok(idx == 3, '自动挑第 3 条（前两条不含目标词 / 与第一句太像）：%s' % idx)
    ok(why == '', '挑得到时不给原因')

    idx0, why0 = SE.CE.auto_pick_index(CAND_POOL[:2], fake)
    ok(idx0 == 0, '一条都不合格 → 0')
    ok('too-similar' in why0, '原因带闸门代码计数：%s' % why0)
    ok(SE.CE.auto_pick_index([], fake) == (0, 'empty'), '没有候选 → empty')


def test_jisho_payload():
    section('9. jisho 子命令把自动挑选结果写进 JSON（autoIndex / autoReason）')
    import argparse
    captured = []
    real_fetch = SE.CE.jisho_fetch
    real_emit = SE.emit
    args = argparse.Namespace(note_id=1621392136371, refresh_jisho=False,
                              jisho_timeout=30.0, max_len=0, json=True)
    try:
        SE.CE.jisho_fetch = lambda card, ns: (list(CAND_POOL), '')
        SE.emit = lambda payload: captured.append(payload)
        rc = SE.cmd_jisho(args)
        ok(rc == 0, '有候选 → 退出码 0')
        payload = captured[-1]
        ok(payload['autoIndex'] == 3, 'autoIndex = 3（1 起，面板直接用）')
        ok(payload['autoReason'] == '', '有自动选择时不报原因')
        ok(len(payload['candidates']) == len(CAND_POOL), '候选清单照常全列')
        ok(payload['candidates'][2]['hasTarget'] is True, '含目标词标记仍按目标词算')

        SE.CE.jisho_fetch = lambda card, ns: (list(CAND_POOL[:2]), '')
        SE.cmd_jisho(args)
        payload = captured[-1]
        ok(payload['autoIndex'] == 0, '没有合格候选 → autoIndex 0')
        ok(payload['autoReason'] != '', '并给出 autoReason，面板翻译给人看')
    finally:
        SE.CE.jisho_fetch = real_fetch
        SE.emit = real_emit


def test_audio_selection():
    section('10. 重新生成音频：句子选择')
    ok(SE.parse_sentence_indexes('all', 2) == [1, 2], 'all → 两句')
    ok(SE.parse_sentence_indexes(None, 2) == [1, 2], 'None → 两句')
    ok(SE.parse_sentence_indexes('2', 2) == [2], '只挑第二句')
    ok(SE.parse_sentence_indexes(' 2 , 1 , 2 ', 2) == [2, 1], '逗号/空格分隔、按出现顺序去重')

    for bad, why in (('3', '越界'), ('x', '非数字'), ('0', '0 不是句子序号')):
        try:
            SE.parse_sentence_indexes(bad, 2)
        except SE.SpecError as exc:
            ok(True, '%s 被拒绝（%s）' % (why, str(exc)[:30]))
        else:
            ok(False, '%s 应该被拒绝' % why)


def test_audio_field():
    section('11. Sentence Audio 拼装：按句子顺序，有空档就不拼')
    card = SE.read_card(1621392136371)
    ok(SE.audio_field_for(card, {}) == '[sound:%s][sound:%s]' % (A1, A2), '两句都有名字 → 按顺序拼')
    ok(SE.audio_field_for(card, {2: 'x.mp3'}) == '[sound:%s][sound:x.mp3]' % A1, '换第二句的名字')
    ok(SE.audio_field_for({'sentences': [{'audio': ''}, {'audio': A2}]}, {}) is None,
       '第一句没音频 → None（拼了会错位）')
    ok(SE.audio_field_for({'sentences': [{'audio': ''}, {'audio': ''}]}, {2: 'x.mp3'}) is None,
       '中间有空档 → None')


def test_regen_audio():
    section('12. regenerate_audio：真合成、演练不上传、真写覆盖同名文件')
    import types
    plan = [{'index': 2, 'jp': S2, 'audio': A2, 'existed': True, 'bytes': 0}]
    real_dir = SE.AUDIO_DIR
    real_store = SE.AK.store_media_file
    real_module = sys.modules.get('edge_tts_min')
    tmp = os.path.join(_WS, 'temp', 'test_sentence_edit_audio')
    os.makedirs(tmp, exist_ok=True)
    uploaded = []
    synth_calls = []
    fake = types.ModuleType('edge_tts_min')

    def fake_synth(text, voice=None):
        synth_calls.append((text, voice))
        return b'x' * 2048

    fake.synth = fake_synth
    try:
        SE.AUDIO_DIR = tmp
        sys.modules['edge_tts_min'] = fake
        made, failed = SE.regenerate_audio(plan, commit=False)
        ok(made == [A2] and failed == [], '演练也真合成（才能提前发现 TTS 坏了）')
        ok(plan[0]['bytes'] == 2048, '回报合成字节数')
        ok(uploaded == [], '演练不上传媒体库')
        ok(synth_calls and synth_calls[-1][0] == S2 and synth_calls[-1][1] == SE.VOICE,
           '按句子现在的文本、用固定音色合成')

        SE.AK.store_media_file = lambda name, path=None, delete_existing=True: uploaded.append(
            (name, delete_existing))
        made, failed = SE.regenerate_audio(plan, commit=True)
        ok(failed == [] and made == [A2], '真写成功')
        ok(uploaded == [(A2, True)], '覆盖媒体库同名文件（deleteExisting=True）')
        ok(os.path.getsize(os.path.join(tmp, A2)) == 2048, '本地 mp3 已落盘')
    finally:
        SE.AUDIO_DIR = real_dir
        SE.AK.store_media_file = real_store
        if real_module is None:
            sys.modules.pop('edge_tts_min', None)
        else:
            sys.modules['edge_tts_min'] = real_module


def main():
    textio.setup()
    install()
    test_read()
    test_nop()
    test_reorder()
    test_replace()
    test_delete()
    test_spec_errors()
    test_helpers()
    test_auto_pick()
    test_jisho_payload()
    test_audio_selection()
    test_audio_field()
    test_regen_audio()
    print()
    if FAILED:
        print('FAILED %d 项：' % len(FAILED))
        for item in FAILED:
            print('  ✗ %s' % item)
        return 1
    print('全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
