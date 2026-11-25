# -*- coding: utf-8 -*-
"""例句编辑（sentence edit）：改一张卡上的例句 —— 替换 / 新增 / 排序 / 删除，
连带重写 ``Sentence HTML``（振假名）、``Sentence Translation``、``Sentence Audio``（配音）。

设计口径
--------
* **句子只有两个来源**：卡上原有的句子，或 jisho.org 的真实语料（``jisho`` 子命令
  列候选；选中的 ``jp`` / ``ruby`` 原样使用，不重渲染）。用户手改的文字由人负责，
  脚本只做机械校验（长度、去重、振假名结构）。
* **本卡型最多两句**：``Japanese Vocabulary`` 的 AINote 是 ①/② 两段，core6000
  流水线把 ``n_sent > 2`` 判成 ``DEFECT_MULTI``；``apply`` 收到 3 句以上直接拒绝。
* **音频跟着句子走，不跟位置走**：新句的 mp3 名字由「noteId + 句子文本哈希」决定，
  调换顺序不会重新合成；被删句子的旧 mp3 留在媒体库不删（可能被别的卡引用）。
* **没改的句子逐字保留**：原文块（可能带字幕 ``<br>``）、旧振假名、旧音频都按
  「句子文本相同」原样回写，不会因为过一遍编辑器就被重新渲染。
* 写库只走 ``writeback.write_fields``（备份 / 写 / 回读），只碰上述四个字段；
  AINote 不在这里写 —— 用 ``note_regen.py`` 按卡上两句重写 ①②。

用法
----
::

    python code\\execution\\sentence_edit.py show  --note-id 1621392136371 --json
    python code\\execution\\sentence_edit.py jisho --note-id 1621392136371 --json
    python code\\execution\\sentence_edit.py apply --note-id 1621392136371 --spec temp\\spec.json --json
    python code\\execution\\sentence_edit.py apply --note-id 1621392136371 --spec temp\\spec.json --commit
    python code\\execution\\sentence_edit.py audio --note-id 1621392136371 --index 2 --commit

``--spec`` 的形状（``sentences`` 的顺序就是卡上的显示顺序）::

    {"note_id": 1621392136371,
     "sentences": [{"jp": "…", "ruby": "<ruby>…", "cn": "…", "audio": "旧.mp3"},
                   {"jp": "…", "cn": "…"}]}

``ruby`` / ``audio`` 可省略：省略时按「句子文本」从卡上原值继承；新句没有 ``ruby``
就交给 ``ruby_engine`` 确定性渲染，没有 ``audio`` 就重新合成。

``jisho`` 的 JSON 里除候选清单还有 ``autoIndex``（1 起；0 = 没有一条合格）与
``autoReason``：自动挑选与 ``core6000`` 的 ``gen`` **同一份规则**（振假名结构、真含
目标词、句长、与第一句相似度），面板据此把「自动挑的那句」预选中——手选例句只是
可选项，不是必经步骤。

``audio`` 只重做配音、不动句子：按句子**现在的文本**重新合成 mp3，覆盖媒体库里的
同名文件（``[sound:]`` 引用不变，所以卡片字段通常一个都不改）。``--index`` 选句子
（``all`` / ``2`` / ``1,2``，默认全部）。这正是「句子没变、但 mp3 读错了/想重录」
的入口——``apply`` 对没改的句子一律沿用旧音频，不会重配。

退出码：0 成功（演练也算）｜1 失败｜2 输入的 spec 不合格（一个字段都不写）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_CODE = os.path.dirname(_HERE)
for _p in (os.path.join(_CODE, 'common'), _HERE, os.path.join(_HERE, 'core6000'),
           os.path.join(_CODE, 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import anki_api as AK            # noqa: E402  Anki 唯一通道
import paths as WSP              # noqa: E402  工作区路径
import ruby_engine as RE         # noqa: E402  确定性振假名
import textio                    # noqa: E402  UTF-8 唯一入口
import writeback as WB           # noqa: E402  写库事务（备份 / 写 / 回读）
import core6000_example as CE    # noqa: E402  split_blocks / split_sentence_html / plain

F_SENT = CE.F_SENT
F_HTML = CE.F_HTML
F_TRANS = CE.F_TRANS
F_AUDIO = CE.F_AUDIO
TOUCH_FIELDS = (F_SENT, F_HTML, F_TRANS, F_AUDIO)

MAX_SENTENCES = 2           # 本卡型的 ①/② 上限（AINote 只有两段）
SENT_MIN, SENT_MAX = 4, 80   # 手改句子的长度护栏（比 Jisho 的 6–45 宽一点）
AUDIO_DIR = os.path.join(WSP.OUT_AUDIO, 'sentence_edit')
AUDIO_PREFIX = 'sentence-edit'
VOICE = 'ja-JP-NanamiNeural'
MIN_MP3_BYTES = 1024
SOUND_RE = re.compile(r'\[sound:([^\]]+)\]')


class SpecError(ValueError):
    """输入的 spec 不合格：一个字段都不写，退出码 2。"""


# ============================================================================
# 读卡
# ============================================================================
def read_card(note_id):
    """Anki 笔记 → 编辑器用的卡结构（句子按 ``<br><br>`` 切块，音频按顺序对齐）。"""
    notes = AK.notes_info([int(note_id)])
    if not notes:
        raise SpecError('noteId %s 在 Anki 里不存在' % note_id)
    note = notes[0]
    fields = {name: (value or {}).get('value', '') for name, value in note['fields'].items()}
    blocks = CE.split_blocks(fields.get(F_SENT, ''))
    html_blocks = (CE.split_sentence_html(fields.get(F_HTML, ''), len(blocks), blocks)
                   if blocks else None)
    trans_blocks = CE.split_blocks(fields.get(F_TRANS, ''))
    sounds = SOUND_RE.findall(fields.get(F_AUDIO, ''))
    sentences = []
    for i, raw in enumerate(blocks):
        jp = CE.plain(raw)
        ruby = (html_blocks[i] if html_blocks and i < len(html_blocks) else '')
        hard, soft = (RE.validate(jp, ruby) if ruby else (['没有振假名'], []))
        sentences.append({
            'index': i + 1,
            'jp': jp,
            'raw': raw,
            'ruby': ruby,
            'cn': trans_blocks[i] if i < len(trans_blocks) else '',
            'audio': sounds[i] if i < len(sounds) else '',
            'rubyOk': not hard,
            'rubyIssues': list(hard) + list(soft),
        })
    return {
        'noteId': int(note_id),
        'word': CE.plain(fields.get('Word', '')),
        'reading': CE.plain(fields.get('Transliteration', '')),
        'meaning': CE.plain(fields.get('Meaning', '')),
        'modelName': note.get('modelName', ''),
        'fields': fields,
        'sentences': sentences,
        'audioFiles': sounds,
    }


def show_payload(card):
    return {
        'ok': True,
        'noteId': card['noteId'],
        'word': card['word'],
        'reading': card['reading'],
        'meaning': card['meaning'],
        'modelName': card['modelName'],
        'max': MAX_SENTENCES,
        'n': len(card['sentences']),
        'sentences': [{k: s[k] for k in ('index', 'jp', 'ruby', 'cn', 'audio',
                                         'rubyOk', 'rubyIssues')}
                      for s in card['sentences']],
        'audioFiles': card['audioFiles'],
    }


# ============================================================================
# 振假名 / 音频名
# ============================================================================
_LEXICON = None


def lexicon():
    """确定性振假名的读音词典（惰性；人工例外 + 本 deck + Sudachi）。"""
    global _LEXICON
    if _LEXICON is None:
        _LEXICON = RE.Lexicon.build(use_deck=True)
    return _LEXICON


def render_ruby(sentence):
    """句子 → ``(ruby_html, 硬伤列表)``；逐字一致是构造出来的。"""
    html = RE.render(sentence, lexicon())
    hard, _soft = RE.validate(sentence, html)
    hard = list(hard)
    bare = RE.bare_kanji(html)
    if bare:
        hard = hard + ['未标假名的汉字：%s' % '、'.join(bare[:6])]
    return html, hard


def audio_name(note_id, sentence):
    """新句的 mp3 名：noteId + 句子文本哈希（跟着内容走，换位置不换文件）。"""
    digest = hashlib.sha1(CE.flatten(sentence).encode('utf-8')).hexdigest()[:10]
    return '%s-%d-%s.mp3' % (AUDIO_PREFIX, int(note_id), digest)


# ============================================================================
# spec → 要写的四个字段
# ============================================================================
def normalize_entries(spec):
    raw = (spec or {}).get('sentences')
    if not isinstance(raw, list) or not raw:
        raise SpecError('spec.sentences 必须是非空数组')
    if len(raw) > MAX_SENTENCES:
        raise SpecError('本卡型最多 %d 句（AINote 只有 ①/② 两段），收到 %d 句'
                        % (MAX_SENTENCES, len(raw)))
    out = []
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise SpecError('spec.sentences[%d] 不是对象' % i)
        jp = str(item.get('jp') or '').strip()
        cn = str(item.get('cn') or '').strip()
        if jp == '':
            raise SpecError('第 %d 句的 jp 是空的' % i)
        n = len(CE.flatten(jp))
        if not SENT_MIN <= n <= SENT_MAX:
            raise SpecError('第 %d 句去空白 %d 字，超出 %d–%d 字' % (i, n, SENT_MIN, SENT_MAX))
        out.append({
            'jp': jp,
            'cn': cn,
            'ruby': str(item.get('ruby') or '').strip(),
            'audio': str(item.get('audio') or '').strip(),
        })
    keys = [CE.flatten(e['jp']) for e in out]
    dupes = sorted({k for k in keys if keys.count(k) > 1})
    if dupes:
        raise SpecError('同一句出现了两次：%s' % '、'.join(dupes))
    return out


def build_fields(card, spec):
    """（卡现值 + spec）→ ``(要写的字段, 计划)``。纯函数，不联网、不写库。"""
    entries = normalize_entries(spec)
    # 旧句子按文本建池：没改的句子原样继承 raw / 振假名 / 音频。
    pool = {}
    for s in card['sentences']:
        pool.setdefault(CE.flatten(s['jp']), s)
    plan = []
    for e in entries:
        key = CE.flatten(e['jp'])
        old = pool.pop(key, None)
        ruby = e['ruby'] or (old['ruby'] if old else '')
        audio = e['audio'] or (old['audio'] if old else '')
        if not ruby:
            ruby, hard = render_ruby(e['jp'])
        else:
            hard, _soft = RE.validate(e['jp'], ruby)
            hard = list(hard)
        if not audio:
            audio = audio_name(card['noteId'], e['jp'])
        plan.append({
            'jp': e['jp'],
            'raw': old['raw'] if old else e['jp'],
            'ruby': ruby,
            'cn': e['cn'] or (old['cn'] if old else ''),
            'audio': audio,
            'inherited': old is not None,
            'hard': hard,
            'needTts': old is None or (not old['audio'] or old['audio'] != audio),
        })
    problems = []
    for i, p in enumerate(plan, 1):
        if not p['cn']:
            problems.append('第 %d 句没有中文译文' % i)
        if p['hard']:
            problems.append('第 %d 句振假名不合格：%s' % (i, '；'.join(p['hard'][:3])))
    if problems:
        raise SpecError('；'.join(problems))
    fields = {
        F_SENT: '<br><br>'.join(p['raw'] for p in plan),
        F_HTML: '<br>'.join(p['ruby'] for p in plan),
        F_TRANS: '<br><br>'.join(p['cn'] for p in plan),
        F_AUDIO: ''.join('[sound:%s]' % p['audio'] for p in plan),
    }
    return fields, plan


# ============================================================================
# 缺译文时的模型翻译（可选；模型只做翻译，不改句子）
# ============================================================================
TRANSLATE_SYSTEM = ('你是日语学习卡片的译者。只翻译给定的日语句子，不改写句子、不补充解释。')
TRANSLATE_PROMPT = '''下面每个条目是日语学习卡上的一个例句。请给出**直译**的中文译文：
一句一条，≤40 个汉字，不带引号、不带编号、不解释。

只输出 JSON：{"translations": ["译文1", "译文2"]}

单词：%s（%s）%s
条目：
%s
'''


def translate_entries(entries, card, args, quiet=False):
    """补 entries 里空着的 cn（模型翻译）。返回被翻译的下标列表。"""
    todo = [i for i, e in enumerate(entries) if not e['cn']]
    if not todo:
        return []
    import llm_client as LC
    cfg = CE.llm_config_or_empty(args)
    payload = '\n'.join('%d. %s' % (n, entries[i]['jp']) for n, i in enumerate(todo, 1))
    messages = [
        {'role': 'system', 'content': TRANSLATE_SYSTEM},
        {'role': 'user', 'content': TRANSLATE_PROMPT % (
            card['word'], card['reading'], card['meaning'], payload)},
    ]
    raw, _usage, _meta = LC.llm_chat(cfg, messages, json_mode=True, stream=False)
    obj = textio.loads_json(raw) if hasattr(textio, 'loads_json') else json.loads(raw)
    got = obj.get('translations') if isinstance(obj, dict) else None
    if not isinstance(got, list) or len(got) < len(todo):
        raise SpecError('模型没返回足够的译文（%s）' % (str(raw)[:120],))
    done = []
    for n, i in enumerate(todo):
        text = re.sub(r'\s+', '', str(got[n] or ''))
        if text:
            entries[i]['cn'] = text[:60]
            done.append(i)
    if not quiet:
        print('  已翻译 %d 句：%s' % (len(done), '、'.join(
            entries[i]['cn'] for i in done)), file=sys.stderr)
    return done


# ============================================================================
# 配音
# ============================================================================
def synth_audio(note_id, plan, quiet=False):
    """给 plan 里 needTts 的句子合成 mp3 并上传媒体库；返回 ``(made, kept, failed)``。"""
    import edge_tts_min as TTS
    os.makedirs(AUDIO_DIR, exist_ok=True)
    existing = set(AK.media_names('%s-*.mp3' % AUDIO_PREFIX))
    made, kept, failed = [], [], []
    for p in plan:
        if not p['needTts']:
            kept.append(p['audio'])
            continue
        name = p['audio']
        path = os.path.join(AUDIO_DIR, name)
        have_file = os.path.exists(path) and os.path.getsize(path) >= MIN_MP3_BYTES
        if have_file and name in existing:
            kept.append(name)
            continue
        try:
            if not have_file:
                data = TTS.synth(CE.plain(p['jp']), voice=VOICE)
                if not data or len(data) < MIN_MP3_BYTES:
                    raise RuntimeError('合成返回空音频（%d 字节）' % len(data or 0))
                with open(path, 'wb') as fh:
                    fh.write(data)
            AK.store_media_file(name, path=path, delete_existing=True)
        except Exception as exc:                    # noqa: BLE001  单句失败不挡其它句
            failed.append({'audio': name, 'error': str(exc)})
            if not quiet:
                print('  ✗ 配音失败 %s：%s' % (name, exc), file=sys.stderr)
            continue
        made.append(name)
    return made, kept, failed


# ============================================================================
# 重新生成音频（句子文本不变，只重做 mp3）
# ============================================================================
def parse_sentence_indexes(spec, count):
    """``all`` / ``2`` / ``1,2`` → 1 起的句子序号列表；越界或非法值直接报 SpecError。"""
    text = str('all' if spec is None else spec).strip().lower()
    if text in ('', 'all', '*'):
        return list(range(1, count + 1))
    picks = []
    for part in re.split(r'[,\s]+', text):
        if part == '':
            continue
        if not part.isdigit():
            raise SpecError('--index 只能是 all 或句子序号（1、2）')
        n = int(part)
        if n < 1 or n > count:
            raise SpecError('第 %d 句不存在（这张卡有 %d 句）' % (n, count))
        if n not in picks:
            picks.append(n)
    if not picks:
        raise SpecError('--index 至少要选一句')
    return picks


def regenerate_audio(plan, commit=True, quiet=False):
    """按句子现在的文本重新合成 mp3，覆盖媒体库同名文件。

    与 ``synth_audio`` 的区别：**不看媒体库有没有同名文件**——这个动作的语义就是
    「重做」，所以每次都真合成，``commit`` 时用 ``delete_existing=True`` 覆盖。
    单句失败不挡其它句（失败清单交给调用方决定写不写字段）。
    """
    import edge_tts_min as TTS
    os.makedirs(AUDIO_DIR, exist_ok=True)
    made, failed = [], []
    for p in plan:
        name = p['audio']
        path = os.path.join(AUDIO_DIR, name)
        try:
            data = TTS.synth(CE.plain(p['jp']), voice=VOICE)
            if not data or len(data) < MIN_MP3_BYTES:
                raise RuntimeError('合成返回空音频（%d 字节）' % len(data or 0))
            with open(path, 'wb') as fh:
                fh.write(data)
            p['bytes'] = len(data)
            if commit:
                AK.store_media_file(name, path=path, delete_existing=True)
            made.append(name)
        except Exception as exc:                    # noqa: BLE001  单句失败不挡其它句
            failed.append({'index': p['index'], 'audio': name, 'error': str(exc)})
            if not quiet:
                print('  ✗ 配音失败 %s：%s' % (name, exc), file=sys.stderr)
    return made, failed


def audio_field_for(card, names):
    """按句子顺序拼 ``Sentence Audio``；序号有空档就返回 None（拼了会错位）。"""
    seq = [names.get(i) or s['audio'] for i, s in enumerate(card['sentences'], 1)]
    while seq and not seq[-1]:
        seq.pop()
    if not seq or any(not n for n in seq):
        return None
    return ''.join('[sound:%s]' % n for n in seq)


# ============================================================================
# 子命令
# ============================================================================
def emit(payload):
    """stdout 只放 JSON（面板/工具按 JSON 解析），人读信息一律走 stderr。"""
    print(json.dumps(payload, ensure_ascii=False, indent=1))


def print_card(card):
    print('%s（%s）noteId %d · %s' % (card['word'], card['reading'], card['noteId'],
                                    card['modelName']), file=sys.stderr)
    for s in card['sentences']:
        print('  %d. %s' % (s['index'], s['jp']), file=sys.stderr)
        print('     ruby: %s' % (s['ruby'] or '(空)'), file=sys.stderr)
        print('     译文: %s ｜ 音频: %s' % (s['cn'] or '(空)', s['audio'] or '(空)'),
              file=sys.stderr)


def print_plan(before, plan, changed):
    print('将写字段：%s' % ('、'.join(changed) if changed else '(没有变化)'), file=sys.stderr)
    for i, p in enumerate(plan, 1):
        print('  %d. %s' % (i, p['jp']), file=sys.stderr)
        print('     ruby: %s' % p['ruby'], file=sys.stderr)
        print('     译文: %s ｜ 音频: %s%s'
              % (p['cn'], p['audio'], '（要重新合成）' if p['needTts'] else '（沿用）'),
              file=sys.stderr)


def cmd_show(args):
    card = read_card(args.note_id)
    print_card(card)
    emit(show_payload(card))
    return 0


def cmd_jisho(args):
    card = read_card(args.note_id)
    first = card['sentences'][0]['jp'] if card['sentences'] else ''
    fake = {'id': card['noteId'], 'word': card['word'], 'reading': card['reading'],
            'sentences': [{'jp': first}]}
    ns = argparse.Namespace(refresh_jisho=bool(args.refresh_jisho),
                            jisho_timeout=args.jisho_timeout, no_dict=False,
                            jisho_max_len=args.max_len)
    cands, why = CE.jisho_fetch(fake, ns)
    forms = CE.target_forms(fake)
    out = []
    for i, c in enumerate(cands, 1):
        jp = c.get('jp') or ''
        out.append({
            'index': i,
            'jp': jp,
            'ruby': c.get('ruby') or '',
            'en': c.get('en') or '',
            'source': c.get('source') or '',
            'url': c.get('url') or '',
            'len': len(CE.flatten(jp)),
            'rubyOk': bool(c.get('ruby_ok')),
            'hasTarget': any(f in jp for f in forms),
            'similarity': round(CE.jisho_similarity(jp, first), 3) if first else 0.0,
            'match': c.get('match') or '',
        })
    # 自动挑选（与 core6000 gen 的自动路径同一份规则）：面板据此预选中，
    # 手选例句只是可选项。0 = 没有一条过闸门的候选，autoReason 说明原因。
    auto_index, auto_reason = CE.auto_pick_index(cands, fake)
    payload = {
        'ok': bool(out),
        'noteId': card['noteId'],
        'word': card['word'],
        'reading': card['reading'],
        'count': len(out),
        'candidates': out,
        'autoIndex': int(auto_index),
        'autoReason': '' if auto_index else auto_reason,
        'reason': why or '',
    }
    print('Jisho 候选 %d 条%s%s'
          % (len(out),
             ('（自动挑第 %d 条）' % auto_index) if auto_index else
             ('（没有能自动挑的：%s）' % auto_reason if auto_reason else ''),
             ('（%s）' % why) if why else ''), file=sys.stderr)
    for c in out:
        print('  %d. [%d字 ｜ %s%s] %s'
              % (c['index'], c['len'], c['source'], '' if c['rubyOk'] else ' ｜振假名不合格',
                 c['jp']), file=sys.stderr)
    emit(payload)
    return 0 if out else 2


def cmd_apply(args):
    card = read_card(args.note_id)
    spec = textio.load_json(args.spec)
    spec_id = spec.get('note_id')
    if spec_id not in (None, '', 0) and int(spec_id) != card['noteId']:
        raise SpecError('spec.note_id=%s 与 --note-id=%s 不一致' % (spec_id, card['noteId']))
    entries = normalize_entries(spec)
    translated = []
    if (args.translate_missing or spec.get('translate_missing') is True):
        translated = translate_entries(entries, card, args)
    fields, plan = build_fields(card, {'sentences': entries})   # 可能抛 SpecError（一个字段都不写）
    before = {f: card['fields'].get(f, '') for f in TOUCH_FIELDS}
    changed = {f: v for f, v in fields.items() if before[f] != v}
    print_plan(before, plan, sorted(changed))

    audio = {'made': [], 'kept': [], 'failed': [],
             'predicted': [p['audio'] for p in plan]}
    if args.commit and changed:
        made, kept, failed = synth_audio(card['noteId'], plan)
        audio.update({'made': made, 'kept': kept, 'failed': failed})
        if failed:
            print('❌ 有句子配音失败，未写库（避免字段引用不存在的音频）', file=sys.stderr)
            emit({'ok': False, 'noteId': card['noteId'], 'commit': True,
                  'error': '配音失败，未写库', 'audio': audio,
                  'candidates': [], 'changed': []})
            return 1

    rep = {'ok': True, 'backup': '', 'bad': {}, 'count': 0}
    if changed:
        # quiet=True：stdout 只留最后那段 JSON，人读信息全部走 stderr。
        rep = WB.write_fields({card['noteId']: changed}, commit=args.commit,
                              label='sentence-edit', quiet=True)
    payload = {
        'ok': rep['ok'],
        'noteId': card['noteId'],
        'word': card['word'],
        'reading': card['reading'],
        'commit': bool(args.commit),
        'nop': not changed,
        'changed': sorted(changed),
        'sentences': [{'index': i, 'jp': p['jp'], 'cn': p['cn'], 'audio': p['audio'],
                       'inherited': p['inherited'], 'needTts': p['needTts'],
                       'translated': (i - 1) in translated}
                      for i, p in enumerate(plan, 1)],
        'before': before,
        'after': fields,
        'audio': audio,
        'backup': rep.get('backup', ''),
        'bad': rep.get('bad', {}),
    }
    if changed:
        print('%s：%d 个字段（%s）'
              % ('已写库' if args.commit else '演练，未写库', len(changed),
                 '、'.join(sorted(changed))), file=sys.stderr)
    else:
        print('没有变化，未写库。', file=sys.stderr)
    emit(payload)
    return 0 if rep['ok'] else 1


def cmd_audio(args):
    card = read_card(args.note_id)
    if not card['sentences']:
        raise SpecError('卡上没有例句，没法配音')
    picks = parse_sentence_indexes(args.index, len(card['sentences']))
    names = {}
    plan = []
    for i, s in enumerate(card['sentences'], 1):
        name = s['audio']
        if not name and i in picks:
            name = audio_name(card['noteId'], s['jp'])
        names[i] = name
        if i in picks:
            plan.append({'index': i, 'jp': s['jp'], 'audio': name,
                         'existed': bool(s['audio']), 'bytes': 0})
    # 句子音频按顺序对齐 [sound:…]；新句前若还有句子没有音频，拼进去会错位。
    need_field = audio_field_for(card, names)
    fresh = [p for p in plan if not p['existed']]
    if fresh and need_field is None:
        raise SpecError('第 %d 句前面还有句子没有音频，直接拼会打乱按顺序对齐；'
                        '请先用「保存例句」保存一次再重配' % fresh[0]['index'])
    before_field = card['fields'].get(F_AUDIO, '')
    field_changed = need_field is not None and need_field != before_field

    print('重新合成 %d 句的音频（%s）%s'
          % (len(plan), '、'.join(str(p['index']) for p in plan),
             '，并更新 Sentence Audio' if field_changed else ''),
          file=sys.stderr)
    for p in plan:
        print('  %d. %s ｜ %s%s'
              % (p['index'], p['jp'], p['audio'],
                 '' if p['existed'] else '（新音频名）'), file=sys.stderr)

    made, failed = regenerate_audio(plan, commit=args.commit)
    rep = {'ok': True, 'backup': '', 'bad': {}, 'count': 0}
    changed = []
    if field_changed and not failed:
        rep = WB.write_fields({card['noteId']: {F_AUDIO: need_field}},
                              commit=args.commit, label='sentence-audio', quiet=True)
        changed = [F_AUDIO]
    verified = False
    if args.commit and not failed:
        # 逐个回读媒体库：换掉的是同名文件，卡片引用不变，靠这里确认上传成功。
        verified = all(p['audio'] in set(AK.media_names(p['audio']) or []) for p in plan)

    ok = rep['ok'] and not failed
    payload = {
        'ok': ok,
        'noteId': card['noteId'],
        'word': card['word'],
        'reading': card['reading'],
        'commit': bool(args.commit),
        'index': picks,
        'n': len(plan),
        'error': ('有句子配音失败，未写库' if failed else ''),
        'sentences': [{k: p[k] for k in ('index', 'jp', 'audio', 'existed', 'bytes')}
                      for p in plan],
        'audio': {'made': made, 'failed': failed},
        'changed': changed,
        'fieldChanged': bool(changed),
        'before': {F_AUDIO: before_field},
        'after': {F_AUDIO: need_field if need_field is not None else before_field},
        'backup': rep.get('backup', ''),
        'bad': rep.get('bad', {}),
        'verified': verified,
    }
    if failed:
        print('❌ 有句子配音失败，未写库（避免字段引用不存在的音频）', file=sys.stderr)
    elif not args.commit:
        print('演练：已合成 %d 个 mp3 到工作区，未上传媒体库、未写库。' % len(made),
              file=sys.stderr)
    else:
        print('已重新生成 %d 句音频并覆盖媒体库同名文件%s。'
              % (len(made), '；Sentence Audio 已写并回读' if changed else ''),
              file=sys.stderr)
    emit(payload)
    return 0 if ok else 1


def build_parser():
    ap = argparse.ArgumentParser(prog='sentence_edit.py',
                                 description='改一张卡上的例句（替换/新增/排序/删除 + 振假名 + 译文 + 配音）')
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('show', help='读卡上现有例句（只读）')
    p.add_argument('--note-id', type=int, required=True)
    p.add_argument('--json', action='store_true')
    p.set_defaults(func=cmd_show)

    p = sub.add_parser('jisho', help='列该卡的 Jisho 真实例句候选（只读）')
    p.add_argument('--note-id', type=int, required=True)
    p.add_argument('--refresh-jisho', action='store_true', help='忽略缓存，重新抓一页 Jisho')
    p.add_argument('--max-len', type=int, default=0, help='只留去空白后 ≤N 字的候选')
    p.add_argument('--jisho-timeout', type=float, default=30.0)
    p.add_argument('--json', action='store_true')
    p.set_defaults(func=cmd_jisho)

    p = sub.add_parser('apply', help='按 spec 写回例句（默认演练，--commit 真写）')
    p.add_argument('--note-id', type=int, required=True)
    p.add_argument('--spec', required=True, help='JSON 文件：{note_id, sentences:[{jp,cn,ruby?,audio?}]}')
    p.add_argument('--commit', action='store_true', help='真写库（备份 + 回读）')
    p.add_argument('--translate-missing', action='store_true',
                   help='新句缺中文译文时先用本地模型翻译（模型只翻译，不改句子）')
    p.add_argument('--model', default=None, help='端点模型 id（覆盖配置）')
    p.add_argument('--profile', default=None, help='local-llm.json 的 profile 名')
    p.add_argument('--base-url', default=None, help='端点 base_url')
    p.add_argument('--api-key', default=None, help='api key')
    p.add_argument('--json', action='store_true')
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser('audio', help='按句子现有文本重新生成音频（覆盖同名 mp3，默认演练）')
    p.add_argument('--note-id', type=int, required=True)
    p.add_argument('--index', default='all',
                   help='要重配的句子：all（默认）/ 2 / 1,2')
    p.add_argument('--commit', action='store_true', help='真上传媒体库并写回字段（备份 + 回读）')
    p.add_argument('--json', action='store_true')
    p.set_defaults(func=cmd_audio)
    return ap


def main(argv=None):
    textio.setup()
    args = build_parser().parse_args(argv)
    with AK.guard():
        try:
            return args.func(args)
        except SpecError as exc:
            print('❌ %s' % exc, file=sys.stderr)
            emit({'ok': False, 'error': str(exc), 'noteId': getattr(args, 'note_id', None)})
            return 2


if __name__ == '__main__':
    raise SystemExit(main())
