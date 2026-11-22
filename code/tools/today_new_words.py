# -*- coding: utf-8 -*-
"""每天从一整部作品的字幕里挑「今天要学」的词，只打一个标签 ``今天学习生词``。

它解决的是什么
------------
「今天学哪 N 个词」每天都要重新决定。**2026-11-01 起分工改成四段**，模型只管
「值不值得学」，机械部分全留给代码：

1. **Sudachi 负责不漏词**：**默认只扫你指定的这一集**（给目录或加 ``--season`` 才整季）；
   逐句分词 → 词典形 → 对 Anki 三个词汇牌组的词表，连续词素拼成的复合词再查一次。
2. **代码负责排除懂的**：按**笔记**判「学过」（任一卡 ``type != 0`` → learned；
   全挂起 → suspended）；**没有 JAR 排名**（字段空 / 0 / 999999）不进名单；
   读音闸（卡片读音与字幕读音取交集，判不了就放行）。
   **JAR > 30000 不再是门槛**（2026-11-01 去掉）：词频高低由模型精排与公式里的
   JAR 项体现，不再直接剔除。
3. **LLM 负责选词**（``rank_gate.py``）：**一集一次调用**，模型读整集台词 + 本集候选，
   按「① 动漫对白实用度 ② 学习/编卡价值 ③ 一般通用度」排出有序名单；跨集按
   归一化名次合并（多集都排得高 → 分高）。名额仍是「内容词 N 个 + 助词/感动词
   ``--particles`` 个」，语气词不会挤掉内容词。
4. **公式只做兜底**：``S = ln(1+occ) + MU*ln(1+eps) + LAM*ln(JAR_MAX/JAR)``。
   模型不可用 / 候选为空 / ``--no-llm-rank`` 时才用它定序；平时只作同分参考与报告列。
5. **义项闸**（``sense_gate.py``）：卡片释义与字幕句义项对不上就不打 tag。
   **默认接着修**（``sense_repair.py``）：给原卡补真实例句（字幕句优先，退回 jisho，
   不退回模型造句）+ 按字幕义项重写 Meaning，重判通过后**按原名次回插名单**；
   修不好的词才被后面的候选补位。``--no-sense-repair`` 退回「只剔不修」。
   修复写卡只走 ``writeback``（备份/写/回读），写库同样受 ``--commit`` 管。
6. **无 JAR 排名**（字段空 / 0 / 999999）：不进今天的名单（没有可比位置），
   但登记到 ``data/daily_new/unranked.json`` 等建卡；``doctor`` 每天用「提示」报
   数量 + 前 5 个。**JAR > 30000 不是门槛**，照常进候选。
7. **全量替换**：先把全库旧的 ``今天学习生词`` 摘掉，再给今天选中的打上。
8. **不去重**：复合词各自独立（``魔神`` / ``魔神族`` 都算候选），同词多写法也不合并。
9. **词性过滤默认关**：``--drop-phrases`` 才会挡掉 Anki 标为惯用句/成句/词缀/
   代词的词（会连带挡掉 おっ / にゃあ 这类想学的词，所以不默认）。

边界
----
* 只写 ``tags``：**不碰** ``due`` / ``ivl`` / ``factor`` / ``type`` / ``queue`` / ``reps`` / ``lapses``；
* 不改任何字段、不改牌组、不建卡、不配音、不动 ``3-专有词汇``；
* 默认演练，显式 ``--commit`` 才真写。

用法
----
::

    # 演练（默认，不写库）：给一集，自动按同目录整季统计
    $PY code\\tools\\today_new_words.py "字幕.srt"

    # 真写
    $PY code\\tools\\today_new_words.py "字幕.srt" --n 30 --commit

    # 给整个目录
    $PY code\\tools\\today_new_words.py "subtitles\\Yani Neko" --commit

    # 纯文本（不扩展同目录，集数按 1 算）
    $PY code\\tools\\today_new_words.py "note.txt" --commit
    Get-Content draft.txt -Encoding UTF8 | & $PY code\\tools\\today_new_words.py - --commit

    # 只清空 / 撤销
    $PY code\\tools\\today_new_words.py --clear --commit
    $PY code\\tools\\today_new_words.py --revert --commit

    # 不用模型（离线 / 省时间）：退回公式排序
    $PY code\\tools\\today_new_words.py "字幕.srt" --no-llm-rank
    $PY code\\tools\\today_new_words.py "字幕.srt" --no-rank-cache   # 强制重排

    # 机器可读结果（供 Web 面板 / 其它脚本消费）：
    #   stdout 是一份 JSON，人读日志全部转到 stderr
    #   （经 cli.py 时前面会多一行「→ script」，按第一个 { 起解析即可）
    $PY code\\tools\\today_new_words.py "字幕.srt" --json

产物
----
* ``data/daily_new/<日期>/picked.json`` —— 入选词 / 精排名次 + 模型理由 / 分数拆解 / 笔记 id
* ``output/daily/today_new_words.md`` —— 给人看的稳定路径报告
* ``data/daily_new/state.json`` —— 回退记录（运行前 / 运行后的 noteId 集合）
* ``data/daily_new/unranked.json`` —— JAR 超范围 / 无排名的待建卡清单（``cli.py unranked`` 看）
* ``data/daily_new/rank_cache.json`` —— 精排缓存（同一集同一候选集不重复问模型）

``--json`` 的 stdout 结构（schema=1）
------------------------------------
``ok / exit_code / source / window / params / counts / ranking / formula / plan /
picked[] / pending[] / dropped[] / dropped_sense[] / sense_repaired[] / write /
artifacts``。``picked[]`` 每行带词形、读音、词性、牌组、级别、JAR、次数、集数、
公式分与三项拆解、模型理由、noteId 列表、首句与例句；面板据此画表格与条形图。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'common'))
sys.path.insert(0, _HERE)

import anki_api as AK            # noqa: E402  Anki 唯一通道
import jp_decks as JD            # noqa: E402  牌组常量
import paths as WSP              # noqa: E402  工作区路径
import rank_gate as RG           # noqa: E402  LLM 精排（一集一次）
import textio                    # noqa: E402  UTF-8 唯一入口
import unranked as UR            # noqa: E402  JAR 超范围/无排名的待办清单
import subtitle_new_words as SW  # noqa: E402  字幕解析 / 分词 / 词表匹配

# ============================================================================
# 配置
# ============================================================================
TAG = '今天学习生词'
UNRANKED = 999999
DEFAULT_N = 30
JAR_MAX = 30000             # 公式里的 JAR 参照上限（**只用来算分**，不再是候选门槛）
DEFAULT_MU = 0.3            # 集数项权重
DEFAULT_LAM = 0.3           # JAR 项权重：2**(1/0.3) ≈ 10
SCOPES = (JD.DECK_MINED, JD.DECK_CORE6000, JD.DECK_KAOKYU)   # 三个词汇卡组
SUBTITLE_EXT = ('.srt', '.vtt', '.ass', '.ssa')
PARTICLE_POS = ('助詞', '感動詞')      # 放开助词的词性（默认每个这类词单独占名额）
# 这些助词子类是语法胶水，没有可讲的词义，不进候选（が/で/を/は/も/から…）
PARTICLE_SKIP_POS1 = ('格助詞', '係助詞', '接続助詞', '準体助詞', '終助詞-接続')
DEFAULT_PARTICLES = 2                 # 每天最多带出几个助词/感动词（0 = 关闭）
DATA_ROOT = os.path.join(WSP.DATA, 'daily_new')
STATE_PATH = os.path.join(DATA_ROOT, 'state.json')
REPORT_PATH = os.path.join(WSP.OUTPUT, 'daily', 'today_new_words.md')
# JAR 超范围 / 无排名的词：不进今天的选择，但记在这儿等建卡（doctor 会提醒）
UNRANKED_PATH = os.path.join(DATA_ROOT, 'unranked.json')
DEFAULT_RANK_K = 40             # 每集让模型给回多少个候选（= 名额 + 缓冲）


# ============================================================================
# 纯函数（不碰 Anki，测试直接喂）
# ============================================================================
def rank_of(word, index):
    """该词所有笔记里的最小 JitenAnimeRank；没有（或 999999）→ UNRANKED。"""
    best = UNRANKED
    for e in index.entries.get(word, ()):
        try:
            j = int(e.jiten or UNRANKED)
        except (TypeError, ValueError):
            j = UNRANKED
        if 0 < j < best:
            best = j
    return best


def notes_of(word, index):
    """词形 → {noteId: [这条笔记的卡]}（一个 note 可能有多张卡）。"""
    out = {}
    for e in index.entries.get(word, ()):
        out.setdefault(int(e.note_id), []).append(e)
    return out


def note_state(cards):
    """一条笔记的状态：任一卡已学 → learned；全部卡挂起 → suspended；否则 new。

    「已学」按笔记判断：同词里已学的那张不该拖累还没学的那张。
    """
    if any(int(c.type) != 0 for c in cards):
        return 'learned'
    if all(int(c.queue) == -1 for c in cards):
        return 'suspended'
    return 'new'


def norm_reading(s):
    """读音归一化：片假名→平假名、去空格。比较读音必须走这一条。"""
    return SW.kata2hira((s or '').replace(' ', '').replace('\u3000', ''))


_READ_SPLIT = re.compile(r'[,、;；/／|｜]+')
_PAREN = re.compile(r'[（(][^）)]{0,24}[）)]')
_KANA_ONLY_CHARS = re.compile(r'[^ぁ-ゖァ-ヺー]')


def card_readings(s):
    """卡片读音字段 → 可能的读音集合。

    真实数据很脏：``から,そら``（多读音）、``(オ) bier,びーる``（带英文）、
    ``くちこたえ``（漏浊点）。这里按分隔符拆、去括号、只留假名，
    拆完为空就当「没写读音」，不参与比较。
    """
    out = set()
    for part in _READ_SPLIT.split(s or ''):
        p = _PAREN.sub('', part)
        p = _KANA_ONLY_CHARS.sub('', norm_reading(p))
        if p:
            out.add(p)
    return out


def reading_ok(entry_reading, observed):
    """卡片的读音和字幕里的读音是否对得上。

    ``頭`` 名下挂着两张卡：``あたま``（头）和 ``かしら``（首领）。字幕说
    ``あたま`` 时只能标前者；不看读音就会把「首领」那张一起标上。
    卡片没写读音（或只有英文）时**放行**——判不了，不误杀。
    """
    cands = card_readings(entry_reading)
    if not cands or not observed:
        return True
    return bool(cands & set(observed))


def new_note_ids(word, index, observed=None):
    """该词名下「没学过、也没挂起、读音对得上」的笔记 id（升序）。"""
    out = []
    for nid, cards in notes_of(word, index).items():
        if note_state(cards) != 'new':
            continue
        if observed and not reading_ok(getattr(cards[0], 'reading', ''), observed):
            continue
        out.append(nid)
    return sorted(out)


def dropped_reading_notes(word, index, observed):
    """因读音对不上被排除的 (noteId, 卡片读音)。"""
    out = []
    for nid, cards in notes_of(word, index).items():
        if note_state(cards) != 'new':
            continue
        er = getattr(cards[0], 'reading', '')
        if observed and not reading_ok(er, observed):
            out.append((nid, er))
    return out


def score_parts(occurrences, episodes, jar, mu=DEFAULT_MU, lam=DEFAULT_LAM,
                jar_max=JAR_MAX):
    """分数拆解 → (次数项, 集数项, 频率项)。JAR 被夹在 1..jar_max。

    ``jar_max`` 只是**算分参照**：JAR ≥ jar_max（含无排名）的频率项一律记 0，
    不会算出负数。门槛不在这一层判。
    """
    occ = math.log1p(max(0, int(occurrences)))
    eps = float(mu) * math.log1p(max(0, int(episodes)))
    j = int(jar) if jar else jar_max
    j = min(max(j, 1), int(jar_max))
    freq = float(lam) * math.log(float(jar_max) / j)
    return occ, eps, freq


def score_of(occurrences, episodes, jar, mu=DEFAULT_MU, lam=DEFAULT_LAM,
             jar_max=JAR_MAX):
    """S = ln(1+occ) + mu*ln(1+eps) + lam*ln(jar_max/JAR)。"""
    return sum(score_parts(occurrences, episodes, jar, mu, lam, jar_max))


def flip_ratio(lam=DEFAULT_LAM):
    """次数翻一倍 ≈ JAR 排名前移多少倍：k = 2**(1/lam)。"""
    return math.inf if not lam else 2 ** (1.0 / float(lam))


def item_key(item):
    """排序：分数降序 → 词形（同分时稳定，不随字典顺序抖动）。"""
    return (-float(item.get('score') or 0.0), item['word'])


def pick_top(items, n):
    """按分数取前 n 个词；候选不足就少取，不硬凑。"""
    return sorted(items, key=item_key)[:max(0, int(n))]


def diff_ids(old_ids, new_ids):
    """旧标签集合 vs 今天入选集合 → 摘除 / 保留 / 新增。"""
    old, new = set(int(x) for x in old_ids), set(int(x) for x in new_ids)
    return {
        'old': sorted(old),
        'new': sorted(new),
        'remove': sorted(old - new),
        'keep': sorted(old & new),
        'add': sorted(new - old),
    }


def fmt_rank(r):
    return '—' if int(r or UNRANKED) >= UNRANKED else str(int(r))


# ============================================================================
# 候选：整部作品扫一遍
# ============================================================================
def episode_sources(path, season=False):
    """输入 → [(标签, 路径)]。

    **默认只筛这一集**（2026-11-01 用户口径）：给一集字幕就只读这一集，不去扫同目录
    其它集——「今天的词」就该只来自今天看的这集，别的集没看过、也不该影响统计。
    要整季得显式说：给**目录**，或对单集加 ``season=True``（CLI ``--season``）。
    子目录（如 ``anki/``）永远不扫，避免同一集被数两遍。
    """
    if path == '-':
        return [('-', '-')]

    if os.path.isdir(path):
        files = [os.path.join(path, n) for n in sorted(os.listdir(path))
                 if os.path.splitext(n)[1].lower() in SUBTITLE_EXT
                 and os.path.isfile(os.path.join(path, n))]
    else:
        ext = os.path.splitext(path)[1].lower()
        if season and ext in SUBTITLE_EXT:
            folder = os.path.dirname(os.path.abspath(path))
            files = [os.path.join(folder, n) for n in sorted(os.listdir(folder))
                     if os.path.splitext(n)[1].lower() in SUBTITLE_EXT
                     and os.path.isfile(os.path.join(folder, n))]
            if os.path.abspath(path) not in {os.path.abspath(f) for f in files}:
                files.insert(0, path)
        else:
            files = [path]

    if not files:
        raise SystemExit('没有找到字幕文件：%s' % path)
    return [(os.path.splitext(os.path.basename(f))[0], f) for f in files]


def collect_stats(sources, index, include_names=False, extra_pos=()):
    """逐集统计 → {词形: {occ, eps, first, examples, readings, pos}}（只统计已在词库里的词）。

    ``readings`` 存的是**词典形读音**（``取り戻した`` → ``とりもどす``），不是活用形读音：
    卡片上的 ``Transliteration`` 写的是词典形，拿活用形去比会整批对不上。
    """
    stats = {}
    lemma_read = {}
    for label, path in sources:
        cues = SW.load_cues(path)
        for cue in cues:
            for h in SW.find_hits(cue.text, index, include_names=include_names,
                                  extra_pos=extra_pos):
                if not include_names and h.name_like:
                    continue
                rec = stats.setdefault(h.word, {
                    'occ': 0, 'eps': set(), 'first': None, 'examples': [],
                    'readings': set(), 'pos': h.pos0, 'pos1': h.pos1,
                    'per_ep': {},
                })
                rec['occ'] += 1
                rec['eps'].add(label)
                rec['per_ep'][label] = rec['per_ep'].get(label, 0) + 1
                if h.pos0 and not rec.get('pos'):
                    rec['pos'] = h.pos0
                if h.pos1 and not rec.get('pos1'):
                    rec['pos1'] = h.pos1
                if not rec['readings']:
                    if h.word not in lemma_read:
                        lemma_read[h.word] = SW.word_reading(h.word) or h.reading
                    if lemma_read[h.word]:
                        rec['readings'].add(lemma_read[h.word])
                if rec['first'] is None:
                    rec['first'] = {'episode': label, 'index': cue.index,
                                    'start': cue.start, 'text': cue.text}
                if (len(rec['examples']) < 3
                        and all(e['text'] != cue.text for e in rec['examples'])):
                    rec['examples'].append({'episode': label, 'index': cue.index,
                                            'start': cue.start, 'text': cue.text})
    # 索引里卡的 type/queue 是检索集合推的；只给命中字幕的词补精确值
    index.refresh_cards([e.card_id for w in stats
                         for e in index.entries.get(w, ())])
    return stats


def build_candidates(stats, index, mu=DEFAULT_MU, lam=DEFAULT_LAM,
                     drop_phrases=False):
    """统计 → 候选词（有 JAR 排名、有未学笔记）→ (items, skipped)。

    **只挡「没有 JAR 排名」的词**（字段空 / 0 / 999999）：它们的排名不可比，
    登记到待建卡清单。有排名但 JAR > 30000 的词照收——重要性交给模型精排
    （公式里 JAR 项对 ≥30000 一律给 0 分），不再用硬门槛一刀切。
    """
    items, skipped = [], {'no_rank': [], 'no_notes': [], 'phrases': [],
                          'reading': [], 'no_rank_items': []}
    for word, st in stats.items():
        jar = rank_of(word, index)
        if jar >= UNRANKED:
            skipped['no_rank'].append(word)
            skipped['no_rank_items'].append({
                'word': word, 'reading': '', 'jiten': jar,
                'occurrences': int(st.get('occ') or 0),
                'episodes': len(st.get('eps') or ()),
                'first': st.get('first'),
            })
            continue
        if drop_phrases:
            ents = index.entries.get(word) or ()
            if ents and all(SW._bad_anki_pos(getattr(e, 'pos', '')) for e in ents):
                skipped['phrases'].append(word)
                continue
        groups = notes_of(word, index)
        observed = {norm_reading(r) for r in (st.get('readings') or ())} - {''}
        is_particle = (st.get('pos') or '') in PARTICLE_POS
        if is_particle and (st.get('pos1') or '') in PARTICLE_SKIP_POS1:
            # 格助词/係助词/接续助词是语法胶水，没有可讲的词义
            skipped.setdefault('glue', []).append(word)
            continue
        nids = sorted(nid for nid, cards in groups.items()
                      if note_state(cards) == 'new'
                      and reading_ok(getattr(cards[0], 'reading', ''), observed))
        pending = False
        if not nids:
            if is_particle:
                # 助词/感动词库里基本没有卡：先带出来，等建卡流程处理
                pending = True
            elif groups and all(note_state(c) != 'new' for c in groups.values()):
                skipped['no_notes'].append(word)
                continue
            else:
                skipped['reading'].append(word)
                continue
        eps = len(st['eps'])
        occ = st['occ']
        items.append({
            'word': word,
            'kind': 'particle' if is_particle else 'word',
            'pending': pending,
            'pos0': st.get('pos') or '',
            'jiten': jar,
            'occurrences': occ,
            'episodes': eps,
            'per_ep': dict(st.get('per_ep') or {}),
            'first': st['first'],
            'examples': st['examples'],
            'score': score_of(occ, eps, jar, mu=mu, lam=lam),
            'notes': nids,
            'readings': sorted(observed),
            'dropped_readings': dropped_reading_notes(word, index, observed),
            'note_cards': {nid: sorted(int(c.card_id) for c in groups[nid])
                           for nid in nids},
        })
    return items, skipped


def _is_particle(it):
    return it.get('kind') == 'particle'


def pick_with_quota(items, n, particles=0, require_notes=False):
    """按「内容词 n 个 + 助词/感动词 particles 个」分两路取词（各自按分数降序）。

    ``particles`` 是助词/感动词单独的名额：它们频次极高（`ね` 一期上百次），
    放进同一个池会把内容词全部挤掉，所以按词性分两路取。

    ``require_notes=True`` 时跳过没有笔记的词（待建卡的助词打不出标签，不该占名额）。
    """
    def _pool(want_particle):
        return [it for it in items
                if _is_particle(it) == want_particle
                and (not require_notes or it.get('notes'))]

    words = sorted(_pool(False), key=item_key)
    parts = sorted(_pool(True), key=item_key)
    return words[:max(0, int(n))] + parts[:max(0, int(particles))]


def plan_pick(items, n, particles=0):
    """候选 → (入选词, 全量排序后的候选)。

    ``particles`` 是助词/感动词单独的名额（见 :func:`pick_with_quota`）。
    """
    picked = pick_with_quota(items, n, particles)
    return picked, sorted(items, key=item_key)


def pick_from_order(order, n, particles=DEFAULT_PARTICLES, require_notes=True):
    """按**给定顺序**取词（LLM 精排的结果用它）：内容词 n 个 + 助词/感动词 particles 个。

    与 :func:`pick_with_quota` 的区别只在「谁定序」：这个不重算分数，顺着传进来的
    顺序走，所以模型排第一的词就是第一个。名额规则不变（语气词不能挤掉内容词）。
    """
    words, parts = [], []
    n, particles = max(0, int(n)), max(0, int(particles))
    for it in order:
        if require_notes and not it.get('notes'):
            continue
        if _is_particle(it):
            if len(parts) < particles:
                parts.append(it)
        elif len(words) < n:
            words.append(it)
        if len(words) >= n and len(parts) >= particles:
            break
    return words + parts


def group_by_episode(items, sources, stats):
    """候选 → 每集一组 ``{'label', 'text', 'items'}``，供 rank_gate 一集一次调用。

    每集的候选只放**该集出现过的词**，并把 ``occurrences`` 换成**该集次数**：
    模型判的是「这一集里这个词实不实用」，拿全作次数会误导。
    """
    by_ep = {}
    for it in items:
        for label in (stats.get(it['word'], {}).get('eps') or ()):
            by_ep.setdefault(label, []).append(it)
    groups = []
    for label, path in sources:
        if label not in by_ep:
            continue
        try:
            text = '\n'.join(c.text for c in SW.load_cues(path))
        except Exception:           # noqa: BLE001  读不了台词就不给语境，不挡流程
            text = ''
        sub = []
        for it in by_ep[label]:
            x = dict(it)
            x['ep_occ'] = (stats.get(it['word'], {}).get('per_ep') or {}).get(
                label, it['occurrences'])
            sub.append(x)
        groups.append({'label': label, 'text': text, 'items': sub})
    return groups


def describe(item, index):
    """给入选词补展示字段：读音用词典形，牌组/级别取代表笔记。"""
    groups = notes_of(item['word'], index)
    entries = [c for nid in item['notes'] for c in groups.get(nid, ())]
    # 代表作优先取「读音与字幕一致」的那张，避免 `頭` 显示成「かしら」
    observed = {norm_reading(r) for r in (item.get('readings') or ())} - {''}
    e0 = next((c for c in entries
               if not observed or norm_reading(c.reading) in observed),
              entries[0] if entries else None)
    item['reading'] = SW.word_reading(item['word']) or (e0.reading if e0 else '')
    item['pos'] = e0.pos if e0 else ''
    item['deck'] = e0.deck if e0 else ''
    item['level'] = e0.level if e0 else ''
    return item


# ============================================================================
# 现场复核
# ============================================================================
def live_check(picked):
    """按笔记回读：卡还在、全是新卡、没挂起。→ (保留, [(词, noteId, 原因)])。"""
    cids = {nid: c for it in picked for nid, c in it['note_cards'].items()}
    all_cids = [cid for v in cids.values() for cid in v]
    info = {int(c['cardId']): c for c in (AK.cards_info(all_cids) if all_cids else [])}
    kept, dropped = [], []
    for it in picked:
        live = []
        for nid in it['notes']:
            cards = [info.get(int(cid)) for cid in cids.get(nid, [])]
            if not cards or any(c is None for c in cards):
                dropped.append((it['word'], nid, '卡已不存在'))
                continue
            if any(int(c['type']) != 0 for c in cards):
                dropped.append((it['word'], nid, '已不是新卡'))
                continue
            if all(int(c['queue']) == -1 for c in cards):
                dropped.append((it['word'], nid, '已挂起'))
                continue
            live.append(nid)
        if live:
            it['notes'] = live
            kept.append(it)
        else:
            dropped.append((it['word'], None, '没有可用笔记'))
    return kept, dropped


def tagged_note_ids():
    return sorted(int(x) for x in AK.find_notes('tag:"%s"' % TAG))


# ============================================================================
# 输出
# ============================================================================
def _first_text(w, limit=40):
    text = ((w.get('first') or {}).get('text') or '').replace('\n', ' ')
    return text if len(text) <= limit else text[:limit] + '…'


def print_picked(items, why_of=None, rank_of=None):
    if not items:
        return
    why_of, rank_of = why_of or {}, rank_of or {}
    print('')
    print('今天要学的词（按精排顺序；内容词在前，助词/感动词在后；分=公式兜底分）：')
    for i, w in enumerate(items, 1):
        first = _first_text(w)
        extra = ''
        if w['word'] in why_of:
            extra = '｜模型第 %d｜%s' % (rank_of.get(w['word']) or 0, why_of[w['word']])
        elif first:
            extra = '｜「%s」' % first
        print('  %2d. %-10s %-12s JAR %-6s ｜%2d 次/%d 集｜分 %.2f｜%d 张笔记%s'
              % (i, w['word'], w.get('reading') or '—', fmt_rank(w.get('jiten')),
                 int(w.get('occurrences') or 0), int(w.get('episodes') or 0),
                 float(w.get('score') or 0), len(w.get('notes') or []), extra))


def _score_rule(mu, lam):
    return ('S = ln(1+次数) + %.2f*ln(1+集数) + %.2f*ln(%d/JAR)'
            '（次数翻一倍 ≈ JAR 前移 %.0f 倍）'
            % (mu, lam, JAR_MAX, flip_ratio(lam)))


def _report_md(source, picked, dropped, plan, n, counts, sense_dropped=None,
               why_of=None, sense_repaired=None):
    why_of = why_of or {}
    sense_repaired = sense_repaired or []
    if counts.get('ranked_by') == 'llm':
        rank_line = ('- 排序：**LLM 精排**（模型 `%s`；一集一次调用；%s 次 / %s 秒%s）'
                     % (counts.get('rank_model') or '?',
                        counts.get('rank_calls'), counts.get('rank_secs'),
                        '，命中缓存' if counts.get('rank_cached') else ''))
    else:
        rank_line = '- 排序：公式兜底（%s）' % _score_rule(counts['mu'], counts['lam'])
    lines = [
        '# 今天学习生词 · %s' % dt.date.today().isoformat(),
        '',
        '- 来源：`%s`' % source,
        '- 生成：%s' % dt.datetime.now().isoformat(timespec='seconds'),
        '- 窗口：%d 集；候选词 %d 个' % (counts['episodes'], counts['candidates']),
        '- 入选：%d 个词 / %d 张笔记（上限 %d 个词）'
        % (len(picked), sum(len(w['notes']) for w in picked), n),
        '- 旧标签：%d 个（保留 %d / 摘除 %d）；本次新增 %d'
        % (len(plan['old']), len(plan['keep']), len(plan['remove']), len(plan['add'])),
        rank_line,
    ]
    if counts.get('score_top') is not None:
        lines.append('- 参考分（公式）：入选最高 %.2f / 最低 %.2f%s'
                     % (counts['score_top'], counts['score_min'],
                        ('；第 %d 名 %.2f' % (n + 1, counts['score_next']))
                        if counts.get('score_next') is not None else ''))
    lines += [
        '',
        '## 今天要学',
        '',
        '| # | 词 | 读音 | 模型理由 | 分 | JAR | 次数 | 集数 | 笔记 |',
        '|---|---|---|---|---:|---:|---:|---:|---:|',
    ]
    for i, w in enumerate(picked, 1):
        reason = (why_of.get(w['word']) or '—').replace('|', '\\|')
        if w.get('sense_repaired'):
            reason += '｜**已修义项**'
        lines.append('| %d | %s | %s | %s | %.2f | %s | %d | %d | %d |' % (
            i, w['word'], w.get('reading') or '', reason,
            float(w.get('score') or 0), fmt_rank(w.get('jiten')),
            int(w['occurrences']), int(w['episodes']), len(w['notes'])))
    lines.append('')
    repaired_ok = [r for r in sense_repaired if r.get('ok')]
    repaired_bad = [r for r in sense_repaired if not r.get('ok')]
    if repaired_ok:
        lines += ['## 义项已修复（照常入选）', '',
                  '卡片释义与字幕句对不上 → 补真实例句 + 修 Meaning，重判通过后回插名单。', '',
                  '| 词 | 释义（旧 → 新） | 新例句（来源） | 写入字段 |',
                  '|---|---|---|---|']
        for r in repaired_ok:
            lines.append('| %s | %s → %s | %s（%s） | %s |' % (
                r['word'], r.get('meaning_old') or '—', r.get('meaning_new') or '—',
                (r.get('sentence') or '（只改释义）')[:40],
                r.get('sentence_source') or '—', '、'.join(r.get('fields') or [])))
        lines += ['']
    if sense_dropped:
        lines += ['## 义项核验被剔除', '',
                  '卡片释义与这句字幕里该词的义项对不上，且**没能自动修好**，'
                  '先不打 tag（卡片本身可能需要改）。', '',
                  '| 词 | 卡片释义 | 字幕句 | 字幕义项 | 理由 |',
                  '|---|---|---|---|---|']
        for d in sense_dropped:
            lines.append('| %s | %s | %s | %s | %s |' % (
                d['word'], d['card_meaning'] or '—', (d['sentence'] or '')[:40],
                d['sense_gloss'] or '—', d['why'] or ''))
        lines += ['']
    if repaired_bad:
        lines += ['## 义项修复失败（维持剔除）', '']
        for r in repaired_bad:
            lines.append('- %s：%s' % (r['word'], r.get('why') or ''))
        lines += ['']
    if dropped:
        lines += ['## 现场复核被剔除', '']
        for word, nid, why in dropped:
            lines.append('- %s%s：%s' % (word, '' if nid is None else '（note %s）' % nid, why))
        lines += ['']
    if counts.get('skipped_no_rank'):
        lines += ['> 另有 %d 个词没有 Jiten 动漫排名（字段空 / 0 / 999999），未参与选择；'
                  '它们记在 `data/daily_new/unranked.json` 待建卡清单。'
                  % counts['skipped_no_rank'], '']
    if counts.get('skipped_notes'):
        lines += ['> 另有 %d 个词没有未学笔记（已学/已挂起），未参与选择。'
                  % counts['skipped_notes'], '']
    if counts.get('skipped_reading'):
        lines += ['> 另有 %d 个词的笔记读音与字幕读音对不上（例如 `頭` 名下挂着'
                  '「かしら＝首领」那张卡，字幕说的是「あたま」），这些笔记未打 tag。'
                  % counts['skipped_reading'], '']
    if counts.get('skipped_phrases'):
        lines += ['> 另有 %d 个词因词性为惯用句/词缀/代词被 --drop-phrases 过滤。'
                  % counts['skipped_phrases'], '']
    lines += [
        '> 回退：`python code\\tools\\today_new_words.py --revert --commit`',
        '> 清空：`python code\\tools\\today_new_words.py --clear --commit`',
        '',
    ]
    return '\n'.join(lines)


def picked_rows(picked, counts, rank_meta=None, why_of=None):
    """入选词 → 机器可读行（picked.json 与 ``--json`` 共用同一份口径）。"""
    why_of = why_of or {}
    rank_of = (rank_meta or {}).get('rank_of') or {}
    rows = []
    for w in picked:
        first_nid = int(w['notes'][0])
        rows.append({
            'word': w['word'], 'reading': w.get('reading') or '',
            'pos': w.get('pos') or '', 'deck': w.get('deck') or '',
            'level': w.get('level') or '',
            'rank': rank_of.get(w['word']),
            'why': why_of.get(w['word']) or '',
            'score': round(float(w.get('score') or 0), 4),
            'score_parts': [round(x, 4) for x in score_parts(
                w['occurrences'], w['episodes'], w['jiten'], counts['mu'],
                counts['lam'])],
            'sense': int(w.get('sense') or 0),
            'card_ok': w.get('card_ok'),
            'sense_why': w.get('sense_why') or '',
            'sense_repaired': bool(w.get('sense_repaired')),
            'occurrences': int(w['occurrences']), 'episodes': int(w['episodes']),
            'jiten': int(w['jiten']),
            # 兼容旧的「一个词一张卡」消费者：noteId = 第一张笔记
            'noteId': first_nid,
            'cardId': int(w['note_cards'][first_nid][0]),
            'notes': [int(x) for x in w['notes']],
            'note_cards': {str(k): [int(c) for c in v]
                           for k, v in (w.get('note_cards') or {}).items()},
            'first': w.get('first'),
            'examples': w.get('examples') or [],
        })
    return rows


def build_payload(source, picked, dropped, plan, n, counts, sense_dropped=None,
                  rank_meta=None, why_of=None, sense_repaired=None):
    """一次选词的完整结果（``picked.json`` 与 ``--json`` 用同一份数据结构）。"""
    flip = flip_ratio(counts['lam'])
    return {
        'schema': 1,
        'tool': 'today-new',
        'tag': TAG,
        'source': source,
        'generated_at': dt.datetime.now().isoformat(timespec='seconds'),
        'n': n,
        'counts': counts,
        'ranking': {
            'by': counts.get('ranked_by'),
            'model': counts.get('rank_model'),
            'calls': counts.get('rank_calls'),
            'secs': counts.get('rank_secs'),
            'cached': counts.get('rank_cached'),
            'rubric': '动漫对白实用度 > 学习/编卡价值 > 一般通用度',
            'per_episode': (rank_meta or {}).get('per_episode'),
        },
        'formula': {'mu': counts['mu'], 'lam': counts['lam'], 'jar_max': JAR_MAX,
                    'flip_ratio': flip if math.isfinite(flip) else None},
        'plan': {'old': len(plan['old']), 'keep': len(plan['keep']),
                 'remove': len(plan['remove']), 'add': len(plan['add'])},
        'picked': picked_rows(picked, counts, rank_meta, why_of),
        'dropped': [{'word': word, 'noteId': nid, 'reason': why}
                    for word, nid, why in dropped],
        'dropped_sense': sense_dropped or [],
        'sense_repaired': sense_repaired or [],
    }


def _rel(path):
    """工作区相对路径（面板显示用；跨盘时退回绝对路径）。"""
    try:
        return os.path.relpath(path, WSP.ROOT).replace('\\', '/')
    except ValueError:
        return path


def write_outputs(source, picked, dropped, plan, n, counts, sense_dropped=None,
                  rank_meta=None, why_of=None, sense_repaired=None):
    today = dt.date.today().isoformat()
    out_dir = os.path.join(DATA_ROOT, today)
    os.makedirs(out_dir, exist_ok=True)
    json_path = os.path.join(out_dir, 'picked.json')
    payload = build_payload(source, picked, dropped, plan, n, counts,
                            sense_dropped, rank_meta=rank_meta, why_of=why_of,
                            sense_repaired=sense_repaired)
    textio.dump_json(payload, json_path)
    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    textio.write_text(REPORT_PATH, _report_md(source, picked, dropped, plan, n,
                                              counts, sense_dropped, why_of,
                                              sense_repaired))
    return json_path, REPORT_PATH


# ============================================================================
# 主流程
# ============================================================================
def sense_filter(picked, order, n, index, buffer=15, particles=0, quiet=False,
                 repair=True, commit=False, llm_cfg=None):
    """义项核验：卡片释义和字幕句义项对不上的词剔掉，用后面的词补位。

    只有模型明确判 ``False`` 才剔；词典查不到 / 模型判不了 → 放行（``None``）。

    ``repair=True`` 时对剔掉的词走 :mod:`sense_repair`：给原卡补真实例句 + 修
    Meaning，**重判不再判 False 的词按原名次回插名单**（不再占用补位）。
    ``commit`` 决定是否真写库（演练只出计划）。修复失败的词维持「剔除 + 补位」。

    ``order`` 是**精排顺序**（LLM 或公式兜底），补位顺着它走；名额仍是
    「内容词 n 个 + 助词/感动词 particles 个」，不能让语气词补位挤掉内容词。
    → (保留的词, 仍被剔的记录, 修复结果记录)
    """
    import sense_gate as SG

    pool = pick_from_order(order, int(n) + int(buffer),
                           max(0, int(particles)) + int(buffer), require_notes=True)
    rows = SG.to_inputs(pool, index)
    if not rows:
        return picked, [], []
    results = SG.judge([r['input'] for r in rows], cfg=llm_cfg, quiet=quiet)

    bad, dropped = {}, []
    for row, res in zip(rows, results):
        it = row['item']
        it['sense'] = res.get('sense') or 0
        it['card_ok'] = res.get('card_ok')
        it['sense_why'] = res.get('why') or ''
        if res.get('card_ok') is False:
            sense = it['sense']
            gloss = ''
            if 0 < sense <= len(row['senses']):
                gloss = '；'.join(row['senses'][sense - 1]['glosses'][:3])
            bad[it['word']] = True
            dropped.append({
                'word': it['word'],
                'note_id': row['input'].get('note_id') or 0,
                'card_meaning': row['input']['card_meaning'],
                'reading': row['input'].get('reading') or '',
                'card_word': row['input'].get('card_word') or '',
                'sentence': row['input']['sentence'],
                'sense': sense,
                'senses': row['senses'],
                'sense_gloss': gloss,
                'dict_pos': (row['senses'][sense - 1].get('pos', '')
                             if 0 < sense <= len(row['senses']) else ''),
                'why': it['sense_why'],
            })

    repaired = []
    if repair and dropped:
        import sense_repair as SR
        repaired = SR.repair(dropped, commit=commit, quiet=quiet)
        fixed = SR.results_fixed_words(repaired)
        for word in fixed:
            bad.pop(word, None)
        for it in pool:
            if it['word'] in fixed:
                it['sense_repaired'] = True
        dropped = [d for d in dropped if d['word'] not in fixed]

    kept = pick_from_order([it for it in pool if it['word'] not in bad],
                           n, particles, require_notes=True)
    return kept, dropped, repaired


def do_pick(a, out=None):
    """跑一次选词。``out`` 收到与 ``--json`` 相同的机器可读结果（供 main 输出）。"""
    result = out if out is not None else {}
    # 人点名的模型/档位（空 = 跟随路由器当下在服务的模型，见 rank_gate.load_cfg）。
    # getattr：其它脚本/测试把 args 传进来时不一定带这两个新参数。
    want_model = getattr(a, 'model', '') or ''
    want_profile = getattr(a, 'profile', '') or ''
    result.setdefault('schema', 1)
    result.setdefault('tool', 'today-new')
    result.setdefault('source', a.input)
    result.setdefault('generated_at',
                      dt.datetime.now().isoformat(timespec='seconds'))
    result.setdefault('commit', bool(a.commit))
    result.setdefault('dry_run', not bool(a.commit))
    index = SW.VocabIndex.load(scopes=SCOPES)
    sources = episode_sources(a.input, season=a.season)
    result['window'] = {'episodes': len(sources), 'season': bool(a.season),
                        'labels': [label for label, _ in sources]}
    result['params'] = {
        'n': a.n, 'particles': a.particles, 'mu': a.mu, 'lam': a.lam,
        'llm_rank': bool(a.llm_rank), 'sense_check': bool(a.sense_check),
        'sense_repair': bool(a.sense_repair), 'season': bool(a.season),
        # 空 = 没点名，精排/义项核验用路由器当下在服务的模型（见 ranking.model）
        'llm_model': want_model, 'llm_profile': want_profile,
    }
    stats = collect_stats(sources, index, include_names=a.include_names,
                          extra_pos=PARTICLE_POS if a.particles > 0 else ())
    items, skipped = build_candidates(stats, index, mu=a.mu, lam=a.lam,
                                      drop_phrases=a.drop_phrases)
    formula_order = sorted(items, key=item_key)

    # ---- 精排：一集一次调用，模型给有序名单；失败/关闭 → 公式顺序兜底 ----
    # 默认模型 = 路由器当下在服务的那个（rank_gate.load_cfg 问 /props）；
    # --model / --profile 是「人明确点名」，点名就不再跟随端点，精排与义项核验共用这份配置。
    llm_cfg = None
    if want_model or want_profile:
        llm_cfg = RG.load_cfg({'model': want_model, 'profile': want_profile})
    order, rank_meta, why_of = formula_order, None, {}
    if a.llm_rank and items:
        groups = group_by_episode(items, sources, stats)
        ranked_pairs, rank_meta = RG.rank_groups(
            groups, k=max(a.n + DEFAULT_RANK_K - DEFAULT_N, a.n + 10),
            use_cache=not a.no_rank_cache, cfg=llm_cfg)
        if ranked_pairs:
            order = [it for it, _why, _s in ranked_pairs]
            why_of = {it['word']: _why for it, _why, _s in ranked_pairs}
            rank_meta['rank_of'] = {it['word']: n + 1
                                    for n, (it, _w, _s) in enumerate(ranked_pairs)}

    picked = pick_from_order(order, a.n, a.particles)
    pending = [it for it in formula_order
               if _is_particle(it) and not it.get('notes')][:max(0, a.particles)]

    sense_dropped, sense_repaired = [], []
    if a.sense_check and picked:
        before = [w['word'] for w in picked]
        picked, sense_dropped, sense_repaired = sense_filter(
            picked, order, a.n, index,
            particles=a.particles, quiet=False,
            repair=a.sense_repair, commit=a.commit, llm_cfg=llm_cfg)
        fixed = [r for r in sense_repaired if r.get('ok')]
        if sense_dropped or fixed:
            print('')
            print('义项核验：剔掉 %d 个词（卡片释义与字幕句对不上）%s'
                  % (len(sense_dropped) + len(fixed),
                     '，修复回插 %d 个' % len(fixed) if fixed else ''))
            for r in sense_repaired:
                print('  %s %-10s %s' % ('✅ 修好' if r.get('ok') else '⏭ 未修',
                                         r['word'], r.get('why') or ''))
            for d in sense_dropped:
                print('  ⛔ %-10s 卡片「%s」｜句子「%s」｜%s'
                      % (d['word'], (d['card_meaning'] or '—')[:14],
                         (d['sentence'] or '')[:20], d['why']))
            after = {w['word'] for w in picked}
            filled = [w['word'] for w in picked if w['word'] not in before]
            if filled:
                print('  补位：%s' % '、'.join(filled))
            elif len(after) < a.n:
                print('  补位不足：最终 %d 个词' % len(after))

    counts = {
        'episodes': len(sources),
        'candidates': len(items),
        'picked': len(picked),
        'notes': sum(len(w['notes']) for w in picked),
        'skipped_no_rank': len(skipped['no_rank']),
        'skipped_notes': len(skipped['no_notes']),
        'skipped_phrases': len(skipped['phrases']),
        'skipped_reading': len(skipped['reading']),
        'sense_dropped': len(sense_dropped),
        'sense_repaired': sum(1 for r in sense_repaired if r.get('ok')),
        'sense_repair_failed': sum(1 for r in sense_repaired if not r.get('ok')),
        'particles': len(pending),
        'mu': a.mu,
        'lam': a.lam,
        'ranked_by': 'llm' if rank_meta and rank_meta.get('returned') else 'formula',
        'rank_model': (rank_meta or {}).get('model'),
        'rank_calls': (rank_meta or {}).get('calls'),
        'rank_secs': (rank_meta or {}).get('secs'),
        'rank_cached': (rank_meta or {}).get('cached'),
        'occ5': sum(1 for w in items if w['occurrences'] >= 5),
        'eps3': sum(1 for w in items if w['episodes'] >= 3),
        'jar4k': sum(1 for w in items if w['jiten'] <= 4000),
        'score_top': round(max(float(w['score']) for w in picked), 2) if picked else None,
        'score_min': round(min(float(w['score']) for w in picked), 2) if picked else None,
        'score_next': next((round(float(w['score']), 2) for w in formula_order
                            if not _is_particle(w)
                            and w['word'] not in {p['word'] for p in picked}
                            and w['word'] not in {d['word'] for d in sense_dropped}),
                           None),
    }
    result['counts'] = counts
    result['skipped'] = {
        'no_rank': counts['skipped_no_rank'],
        'no_notes': counts['skipped_notes'],
        'reading': counts['skipped_reading'],
        'phrases': counts['skipped_phrases'],
        'unranked': 0,
    }

    print('来源：%s' % a.input)
    if len(sources) > 1:
        print('窗口：%d 集（整季/整目录）' % counts['episodes'])
    else:
        print('窗口：1 集（只筛这一集；要看整季请给目录或加 --season）')
    print('候选：%d 个词（有 JAR 排名、有未学笔记）' % counts['candidates'])
    print('  排除：无 JAR 排名 %d / 没有未学笔记 %d / 读音对不上 %d'
          % (counts['skipped_no_rank'], counts['skipped_notes'],
             counts['skipped_reading']))
    if rank_meta and rank_meta.get('returned'):
        if rank_meta.get('cached'):
            print('排序：LLM 精排（模型 %s；%d 集 / 命中缓存，未重新调用）'
                  % (rank_meta.get('model') or '?',
                     rank_meta.get('episodes') or len(sources)))
        else:
            print('排序：LLM 精排（模型 %s；%d 集 / %d 次调用 / %.1fs / %d 路并行）'
                  % (rank_meta.get('model') or '?',
                     rank_meta.get('episodes') or len(sources),
                     rank_meta.get('calls') or 0, rank_meta.get('secs') or 0,
                     rank_meta.get('workers') or 1))
    else:
        print('排序：公式兜底（%s）' % ('模型未给出可用名单' if a.llm_rank
                                        else '已 --no-llm-rank'))
        print('公式：%s' % _score_rule(a.mu, a.lam))
    print('分布：出现≥5 %d 个 / 跨集≥3 %d 个 / JAR≤4000 %d 个'
          % (counts['occ5'], counts['eps3'], counts['jar4k']))
    print('入选：%d 个词 / %d 张笔记（上限 %d 个词）'
          % (len(picked), counts['notes'], a.n))

    if not picked:
        print('')
        print('没有可选的词：本次不改库，旧的「%s」原样保留。' % TAG)
        print('（若确实要清空，显式加 --clear --commit。）')
        result.update({'ok': False, 'exit_code': 2,
                       'error': '没有可选的词：本次不改库，旧标签原样保留。'})
        return 2

    picked, dropped = live_check(picked)
    if dropped:
        print('')
        print('现场复核剔除：')
        for word, nid, why in dropped[:20]:
            print('  ⛔ %-10s %s%s' % (word, '' if nid is None else '（note %s）' % nid, why))
        if len(dropped) > 20:
            print('  … 共 %d 条' % len(dropped))
    if not picked:
        print('')
        print('现场复核后没有可用的词：本次不改库。')
        result.update({
            'ok': False, 'exit_code': 2,
            'error': '现场复核后没有可用的词：本次不改库。',
            'dropped': [{'word': word, 'noteId': nid, 'reason': why}
                        for word, nid, why in dropped],
        })
        return 2

    counts['notes'] = sum(len(w['notes']) for w in picked)
    counts['picked'] = len(picked)
    for w in picked:
        describe(w, index)

    notes = [nid for w in picked for nid in w['notes']]
    plan = diff_ids(tagged_note_ids(), notes)

    # 机器可读结果：与 picked.json 同源，额外带上窗口 / 参数 / 待建卡 / 写入状态。
    result.update(build_payload(a.input, picked, dropped, plan, a.n, counts,
                                sense_dropped, rank_meta=rank_meta,
                                why_of=why_of, sense_repaired=sense_repaired))
    result['pending'] = [{
        'word': w['word'],
        'reading': w.get('reading') or SW.word_reading(w['word']),
        'pos': w.get('pos') or '',
        'jiten': int(w['jiten']),
        'occurrences': int(w['occurrences']),
        'episodes': int(w['episodes']),
        'score': round(float(w.get('score') or 0), 4),
        'first': w.get('first'),
    } for w in pending]
    result['window'] = {'episodes': len(sources), 'season': bool(a.season),
                        'labels': [label for label, _ in sources]}
    result['params'] = {
        'n': a.n, 'particles': a.particles, 'mu': a.mu, 'lam': a.lam,
        'llm_rank': bool(a.llm_rank), 'sense_check': bool(a.sense_check),
        'sense_repair': bool(a.sense_repair), 'season': bool(a.season),
        'llm_model': want_model, 'llm_profile': want_profile,
    }

    print_picked(picked, why_of, (rank_meta or {}).get('rank_of'))
    if pending:
        print('')
        print('本作高分助词/感动词（库里没有卡，待建卡；名额 %d）：' % a.particles)
        for w in pending:
            print('  ＊ %-8s ｜%d 次/%d 集｜分 %.2f｜「%s」'
                  % (w['word'], int(w['occurrences']), int(w['episodes']),
                     float(w['score'] or 0),
                     ((w.get('first') or {}).get('text') or '')[:24]))
    print('')
    if counts['score_min'] is not None:
        if counts.get('ranked_by') == 'llm':
            print('排序：模型定序；公式分仅作参考（入选 %.2f–%.2f）'
                  % (counts['score_min'], counts['score_top']))
        else:
            print('分数：入选最高 %.2f / 最低 %.2f%s'
                  % (counts['score_top'], counts['score_min'],
                     ('；第 %d 名 %.2f' % (a.n + 1, counts['score_next']))
                     if counts['score_next'] is not None else ''))
    print('旧标签：%d 个；保留 %d；摘除 %d；新增 %d'
          % (len(plan['old']), len(plan['keep']),
             len(plan['remove']), len(plan['add'])))

    # ---- 无 JAR 排名：登记待办（演练只报数，不落盘） ----
    no_rank_items = [it for it in (skipped.get('no_rank_items') or []) if it.get('word')]
    counts['unranked'] = len(no_rank_items)
    result['skipped']['unranked'] = len(no_rank_items)
    if no_rank_items:
        for it in no_rank_items:
            if not it.get('reading'):
                it['reading'] = SW.word_reading(it['word'])
        if a.commit:
            # 补上排名（任何 1..UNRANKED-1 的值）就算可选中 → 从清单出清
            resolved = [w for w in stats if 0 < rank_of(w, index) < UNRANKED]
            gone = UR.prune(resolved)
            reg = UR.remember(no_rank_items, source=a.input)
            counts['unranked_total'] = reg['total']
            print('待建卡清单：%d 个词没有 JAR 排名 → 新增 %d / 更新 %d / 共 %d%s'
                  % (len(no_rank_items), reg['added'], reg['updated'], reg['total'],
                     ('；已补上 JAR 出清 %d 个（%s）' % (len(gone), '、'.join(gone[:8])))
                     if gone else ''))
        else:
            print('待建卡清单：%d 个词没有 JAR 排名（演练不落盘，--commit 才登记）'
                  % len(no_rank_items))
    print('')
    print('模式：%s' % ('★ 真写库' if a.commit else '演练（不写库，加 --commit 才写）'))
    if not a.commit:
        result.update({
            'ok': True, 'exit_code': 0, 'commit': False, 'dry_run': True,
            'write': {'committed': False, 'verified': None, 'removed': 0,
                      'added': 0, 'tagged': 0},
            'artifacts': None,
        })
        print('演练结束，未写库。')
        return 0

    # 写库前留退路：先记下运行前的标签集合，再动库。
    textio.dump_json({
        'tag': TAG,
        'source': a.input,
        'generated_at': dt.datetime.now().isoformat(timespec='seconds'),
        'n': a.n,
        'before': plan['old'],
        'after': plan['new'],
        'words': [{'word': w['word'], 'notes': [int(x) for x in w['notes']]}
                  for w in picked],
    }, STATE_PATH)

    if plan['remove']:
        AK.remove_tags(plan['remove'], [TAG])
    if plan['add']:
        AK.add_tags(plan['add'], [TAG])

    after = tagged_note_ids()
    ok = set(after) == set(plan['new'])
    print('')
    print('=' * 88)
    print('写入结果')
    print('=' * 88)
    print('  摘除 %d 个；新增 %d 个；当前「%s」共 %d 个'
          % (len(plan['remove']), len(plan['add']), TAG, len(after)))
    print('  回读校验%s' % ('通过' if ok else '失败'))
    if not ok:
        missing = sorted(set(plan['new']) - set(after))
        extra = sorted(set(after) - set(plan['new']))
        print('  ⚠ 缺失 %d 个：%s' % (len(missing), missing[:10]))
        print('  ⚠ 多出 %d 个：%s' % (len(extra), extra[:10]))
        print('  先跑 --revert --commit 恢复到运行前，再把上面几个 noteId 报给用户。')

    json_path, report_path = write_outputs(a.input, picked, dropped, plan, a.n,
                                           counts, sense_dropped,
                                           rank_meta=rank_meta, why_of=why_of,
                                           sense_repaired=sense_repaired)
    print('')
    print('产物：')
    print('  %s' % json_path)
    print('  %s' % report_path)
    print('')
    print('Anki 浏览器搜索：tag:"%s"' % TAG)
    print('回退：python code\\tools\\today_new_words.py --revert --commit')
    result.update({
        'ok': bool(ok), 'exit_code': 0 if ok else 1, 'commit': True,
        'dry_run': False,
        'write': {'committed': True, 'verified': bool(ok),
                  'removed': len(plan['remove']), 'added': len(plan['add']),
                  'tagged': len(after)},
        'artifacts': {'picked_json': _rel(json_path),
                      'report_md': _rel(report_path)},
    })
    return 0 if ok else 1


def do_clear(a):
    old = tagged_note_ids()
    print('清空标签：%s' % TAG)
    print('当前命中 %d 个笔记' % len(old))
    print('模式：%s' % ('★ 真写库' if a.commit else '演练（不写库，加 --commit 才写）'))
    if not a.commit:
        return 0
    textio.dump_json({
        'tag': TAG,
        'source': '--clear',
        'generated_at': dt.datetime.now().isoformat(timespec='seconds'),
        'before': old,
        'after': [],
    }, STATE_PATH)
    if old:
        AK.remove_tags(old, [TAG])
    after = tagged_note_ids()
    print('已摘除 %d 个；当前剩 %d 个%s'
          % (len(old) - len(after), len(after),
             ('：' + str(after[:10])) if after else ''))
    return 0 if not after else 1


def do_revert(a):
    if not os.path.exists(STATE_PATH):
        raise SystemExit('找不到回退记录 %s（先确认确实跑过 --commit）' % STATE_PATH)
    st = textio.load_json(STATE_PATH)
    tag = st.get('tag') or TAG
    before = [int(x) for x in (st.get('before') or [])]
    if tag != TAG:
        raise SystemExit('回退记录的标签是 %s，不是 %s；停手问用户。' % (tag, TAG))
    plan = diff_ids(tagged_note_ids(), before)
    print('回退：恢复到上一次运行前的「%s」集合' % TAG)
    print('当前 %d 个 → 目标 %d 个；摘除 %d；补回 %d'
          % (len(plan['old']), len(before), len(plan['remove']), len(plan['add'])))
    print('模式：%s' % ('★ 真写库' if a.commit else '演练（不写库，加 --commit 才写）'))
    if not a.commit:
        return 0
    if plan['remove']:
        AK.remove_tags(plan['remove'], [TAG])
    if plan['add']:
        # 只补回仍然存在的笔记，避免 AnkiConnect 对已删 note 报错。
        alive = set(AK.notes_map(plan['add']))
        add = [nid for nid in plan['add'] if nid in alive]
        if add:
            AK.add_tags(add, [TAG])
        gone = len(plan['add']) - len(add)
        if gone:
            print('  ⚠ %d 个旧笔记已不存在，未补回' % gone)
    after = tagged_note_ids()
    ok = set(after) == set(before)
    st['reverted_at'] = dt.datetime.now().isoformat(timespec='seconds')
    st['after_actual'] = after
    textio.dump_json(st, STATE_PATH)
    print('回读校验%s；当前 %d 个' % ('通过' if ok else '失败', len(after)))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(
        description='每天从整部作品字幕里挑 N 个词，只打标签「%s」' % TAG)
    ap.add_argument('input', nargs='?', default=None,
                    help='字幕（.srt/.vtt/.ass/.txt）、作品目录，或 - 读 stdin；--clear/--revert 时可省')
    ap.add_argument('--n', type=int, default=DEFAULT_N,
                    help='每天选多少个词（默认 %d）；名额按词算' % DEFAULT_N)
    ap.add_argument('--mu', type=float, default=DEFAULT_MU,
                    help='集数项权重（默认 %.2f；0 = 完全不看跨集）' % DEFAULT_MU)
    ap.add_argument('--lam', type=float, default=DEFAULT_LAM,
                    help='JAR 项权重（默认 %.2f；2**(1/lam) = 次数翻倍等价于 JAR 前移的倍数）'
                         % DEFAULT_LAM)
    ap.add_argument('--particles', type=int, default=DEFAULT_PARTICLES,
                    help='助词/感动词单独占几个名额（默认 %d；0 = 不选这类词）'
                         % DEFAULT_PARTICLES)
    ap.add_argument('--season', action='store_true',
                    help='给单集时扩到同目录整季（默认只筛这一集）')
    ap.add_argument('--drop-phrases', action='store_true',
                    help='挡掉 Anki 标为惯用句/成句/词缀/代词的词（会连带挡掉 おっ/にゃあ 这类词）')
    ap.add_argument('--no-sense-check', dest='sense_check', action='store_false',
                    help='跳过义项核验（默认开：卡片释义与字幕句义项对不上就不打 tag）')
    ap.add_argument('--no-sense-repair', dest='sense_repair', action='store_false',
                    help='义项核验被剔的词不自动修卡（默认修：补真实例句 + 修 Meaning，'
                         '重判通过就照常入选；写库仍受 --commit 管）')
    ap.add_argument('--no-llm-rank', dest='llm_rank', action='store_false',
                    help='关掉 LLM 精排，退回公式排序（离线/省时间用）')
    ap.add_argument('--no-rank-cache', action='store_true',
                    help='精排不吃缓存，强制重新问模型')
    ap.add_argument('--model', metavar='ID',
                    help='钉住精排/义项核验用的模型 id（默认 = 路由器当下在服务的那个）')
    ap.add_argument('--profile', metavar='NAME',
                    help='用 local-llm.json 里哪一档（换端点/窗口走这个；默认跟随路由器）')
    ap.add_argument('--include-names', action='store_true',
                    help='保留人名/专有名词（默认过滤）')
    ap.add_argument('--clear', action='store_true', help='清空「%s」标签' % TAG)
    ap.add_argument('--revert', action='store_true', help='恢复到上一次运行前的标签集合')
    ap.add_argument('--json', action='store_true',
                    help='stdout 输出机器可读 JSON（人读日志转到 stderr）')
    ap.add_argument('--commit', action='store_true', help='真写库（不加则只演练）')
    a = ap.parse_args(argv)

    if a.clear and a.revert:
        ap.error('--clear 与 --revert 只能选一个')
    if not a.clear and not a.revert:
        if not a.input:
            ap.error('需要输入（字幕/目录/- stdin）；--clear/--revert 才可省略')
        if a.n <= 0:
            ap.error('--n 必须大于 0')

    with AK.guard():
        if a.json:
            out = {}
            mode = 'clear' if a.clear else ('revert' if a.revert else 'pick')
            real_stdout = sys.stdout
            sys.stdout = sys.stderr          # 人读日志/子脚本输出不污染 JSON
            try:
                if a.clear:
                    code = do_clear(a)
                elif a.revert:
                    code = do_revert(a)
                else:
                    code = do_pick(a, out)
            finally:
                sys.stdout = real_stdout
            if mode != 'pick':
                out = {'schema': 1, 'tool': 'today-new', 'mode': mode,
                       'ok': code == 0, 'exit_code': code, 'source': a.input}
            out.setdefault('mode', mode)
            out.setdefault('ok', code == 0)
            out.setdefault('exit_code', code)
            sys.stdout.flush()
            print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
            return code
        if a.clear:
            return do_clear(a)
        if a.revert:
            return do_revert(a)
        return do_pick(a)


if __name__ == '__main__':
    raise SystemExit(main())
