#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""学习分析（study profile）——只读 live 收藏，出「去重词汇量 / 学习速度 / 留存 / 负荷」。

    python code/analysis/study_profile.py stats
    python code/analysis/study_profile.py stats --json --out temp/study.json
    python code/analysis/study_profile.py report
    python code/analysis/study_profile.py report --json --target 10000

设计边界：

* **只读**：走 ``anki_api.Snapshot`` 复制 live 收藏（含 -wal/-shm），跑完即删；
  不 ``sqlite3.connect`` 真收藏，不写 due/ivl/factor/type/queue/reps/lapses，不改字段/标签。
* **确定性**：不调模型、不联网；同样的收藏和时钟得到同样的 JSON。
* **去重**：一个词形（NFKC + trim）只算一次；同一词多张卡取最早的首次复习日。
* **日界**：Anki ``rollover``（本库 04:00）+ 收藏 ``creationOffset``（本库 UTC+08:00）。
  本机没有 tzdata，所以用固定偏移，不引入 IANA 时区包。

报告落盘（被 .gitignore 忽略）：

    output/reports/study/study-YYYY-MM-DD.json
    output/reports/study/study-YYYY-MM-DD.md
    output/reports/study/study-latest.json
    output/reports/study/study-latest.md
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import math
import os
import re
import sys
import unicodedata

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, '..', 'common'))

import anki_api as AK          # noqa: E402  Anki 唯一通道（这里只用只读快照）
import jp_decks as JD          # noqa: E402  牌组/级别/频段口径
import paths as WSP            # noqa: E402  工作区路径唯一来源
import textio                  # noqa: E402  UTF-8 stdio 唯一入口
from anki_stats import due_stats, fmt_ms, live_mtime, provenance  # noqa: E402

SCHEMA = 1
TOOL = 'study-profile'
REPORT_DIR = os.path.join(WSP.OUTPUT, 'reports', 'study')

VOCAB_MODELS = ('Japanese Vocabulary', 'eggrolls-JLPT10k-v3.5')
GRAMMAR_MODEL = 'どんなときどう使う日本語表現文型Note'
PROPER_MODEL = 'Japanese Proper Noun'

WORD_FIELDS = {
    'Japanese Vocabulary': 'Word',
    'eggrolls-JLPT10k-v3.5': 'VocabKanji',
}
READING_FIELDS = {
    'Japanese Vocabulary': 'Transliteration',
    'eggrolls-JLPT10k-v3.5': 'VocabFurigana',
}
# 数据质量：每个模型自己有什么字段就查什么，避免把「另一个模型没这个字段」误算成缺失。
QUALITY_FIELDS = {
    'Japanese Vocabulary': {
        'reading': 'Transliteration',
        'meaning': 'Meaning',
        'example': 'Sentence',
        'audio': 'Word Audio',
        'note': 'AINote',
        'jiten': 'JitenAnimeRank',
    },
    'eggrolls-JLPT10k-v3.5': {
        'reading': 'VocabFurigana',
        'meaning': 'VocabDefSC',
        'example': 'SentKanji1',
        'audio': 'VocabAudio',
        'jiten': 'JitenAnimeRank',
    },
}

WINDOWS = (('1d', 1), ('7d', 7), ('14d', 14), ('30d', 30),
           ('90d', 90), ('180d', 180), ('365d', 365))
WINDOW_LABELS = {
    '1d': '最近 1 天', '7d': '最近 7 天', '14d': '最近 2 周',
    '30d': '最近 30 天', '90d': '最近 3 个月', '180d': '最近半年',
    '365d': '最近一年',
}
JITEN_BANDS = (
    (0, 3000, '≤3000'),
    (3001, 6000, '3001–6000'),
    (6001, 12000, '6001–12000'),
    (12001, 24000, '12001–24000'),
    (24001, 10 ** 9, '>24000'),
)
MILESTONES = (3000, 4000, 5000, 6000, 8000, 10000, 15000, 20000)
DEPTH_BANDS = (
    (0, 6, '<7 天'),
    (7, 20, '7–20 天'),
    (21, 89, '21–89 天'),
    (90, 179, '90–179 天'),
    (180, 364, '180–364 天'),
    (365, 10 ** 9, '≥365 天'),
)
WEEKDAY_LABELS = ('周一', '周二', '周三', '周四', '周五', '周六', '周日')


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def normalize_word(value):
    """词形归一化：NFKC + trim；空值给空串。"""
    return unicodedata.normalize('NFKC', str(value or '')).strip()


def _as_int(value):
    if value is None:
        return None
    text = str(value).strip()
    if text == '':
        return None
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def _decode(value):
    if isinstance(value, bytes):
        return value.decode('utf-8', 'replace')
    return value


def _config_value(con, key, default):
    try:
        row = con.execute('SELECT val FROM config WHERE key=?', (key,)).fetchone()
    except Exception:
        return default
    if row is None:
        return default
    value = _decode(row['val'])
    if value is None or str(value).strip() == '':
        return default
    return value


def _round(value, digits=2):
    return None if value is None else round(float(value), digits)


def _pct(part, total):
    return round(100.0 * part / total, 2) if total else 0.0


def _fmt_int(value):
    return '—' if value is None else format(int(value), ',')


def _fmt_pct(value):
    return '—' if value is None else '%.2f%%' % float(value)


def _tz(offset_minutes):
    return datetime.timezone(datetime.timedelta(minutes=int(offset_minutes)))


def _local_dt(ms, tz):
    return datetime.datetime.fromtimestamp(ms / 1000, tz)


def _day_key(ms, tz, rollover):
    """epoch 毫秒 → 按 Anki 换日规则折算后的日期。"""
    return (_local_dt(ms, tz) - datetime.timedelta(hours=int(rollover))).date()


def _window_total(daily_counts, start, end):
    return sum(n for d, n in daily_counts.items() if start <= d <= end)


def _rank_band(rank):
    if rank is None:
        return '未排名'
    for lo, hi, label in JITEN_BANDS:
        if lo <= rank <= hi:
            return label
    return '>24000'


def _read_timing(con, offset_minutes=None, rollover=None):
    if offset_minutes is None:
        raw = _config_value(con, 'creationOffset', '-480')
        try:
            offset_minutes = -int(float(raw))
        except (TypeError, ValueError):
            offset_minutes = 480
    if rollover is None:
        raw = _config_value(con, 'rollover', '4')
        try:
            rollover = int(float(raw))
        except (TypeError, ValueError):
            rollover = 4
    return int(offset_minutes), int(rollover)


def _streak(days, today):
    if not days:
        return 0
    anchor = today if today in days else today - datetime.timedelta(days=1)
    count = 0
    while anchor in days:
        count += 1
        anchor -= datetime.timedelta(days=1)
    return count


def _longest_streak(days):
    longest = 0
    previous = None
    run = 0
    for day in sorted(days):
        if previous is not None and day == previous + datetime.timedelta(days=1):
            run += 1
        else:
            run = 1
        longest = max(longest, run)
        previous = day
    return longest


def _retention(con, since_ms=None):
    sql = 'SELECT COUNT(*) AS n, SUM(ease=1) AS again FROM revlog'
    params = ()
    if since_ms is not None:
        sql += ' WHERE id >= ?'
        params = (int(since_ms),)
    row = con.execute(sql, params).fetchone()
    reviews = int(row['n'] or 0)
    again = int(row['again'] or 0)
    return {'reviews': reviews, 'again': again, 'rate': _pct(reviews - again, reviews)}


# ---------------------------------------------------------------------------
# 主计算
# ---------------------------------------------------------------------------
def compute_profile(snap, now=None, offset_minutes=None, rollover=None,
                    target=None, source='live', collection_path=None,
                    collection_mtime=None):
    """从只读 Snapshot 算出完整 profile（纯函数：不写文件、不联网）。"""
    con = snap.con
    offset_minutes, rollover = _read_timing(con, offset_minutes, rollover)
    tz = _tz(offset_minutes)
    if now is None:
        now = datetime.datetime.now(tz)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=tz)
    else:
        now = now.astimezone(tz)
    now_ts = int(now.timestamp())
    today = _day_key(now_ts * 1000, tz, rollover)

    decks = snap.decks()
    notetypes = snap.notetype_map()
    name_by_mid = {mid: info[0] for mid, info in notetypes.items()}
    mid_by_name = {info[0]: mid for mid, info in notetypes.items()}

    cards_by_nid = collections.defaultdict(list)
    for row in con.execute('SELECT id, nid, did, type, queue, ivl, factor, reps, lapses, due FROM cards'):
        cards_by_nid[int(row['nid'])].append({
            'id': int(row['id']), 'did': int(row['did']), 'type': int(row['type']),
            'queue': int(row['queue']), 'ivl': int(row['ivl'] or 0),
            'factor': int(row['factor'] or 0), 'reps': int(row['reps'] or 0),
            'lapses': int(row['lapses'] or 0), 'due': int(row['due'] or 0),
        })

    first_by_nid = {}
    for row in con.execute('SELECT c.nid AS nid, MIN(r.id) AS first FROM revlog r '
                           'JOIN cards c ON c.id = r.cid GROUP BY c.nid'):
        first_by_nid[int(row['nid'])] = int(row['first'])

    warnings = []
    vocab_mids = [mid_by_name[name] for name in VOCAB_MODELS if name in mid_by_name]
    missing_models = [name for name in VOCAB_MODELS if name not in mid_by_name]
    if missing_models:
        warnings.append('缺少笔记类型：%s' % '、'.join(missing_models))
    grammar_mid = mid_by_name.get(GRAMMAR_MODEL)
    proper_mid = mid_by_name.get(PROPER_MODEL)

    rows = []
    if vocab_mids:
        placeholders = ','.join('?' * len(vocab_mids))
        rows = con.execute('SELECT id, mid, tags, flds FROM notes WHERE mid IN (%s)' % placeholders,
                           vocab_mids).fetchall()

    quality = collections.defaultdict(lambda: collections.Counter())
    vocab_notes = []
    empty_word = 0
    for row in rows:
        nid = int(row['id'])
        mid = int(row['mid'])
        model = name_by_mid.get(mid, '?')
        fields = snap.split_fields(mid, row['flds'])
        word = normalize_word(fields.get(WORD_FIELDS.get(model, 'Word')))
        cards = cards_by_nid.get(nid, [])
        studied = any(card['reps'] > 0 for card in cards)
        mature = any(card['type'] == 2 and card['ivl'] >= 21 for card in cards)
        max_ivl = max((card['ivl'] for card in cards), default=0)
        lapses = max((card['lapses'] for card in cards), default=0)
        deck = decks.get(cards[0]['did'], '未知牌组') if cards else '未知牌组'
        tags = (row['tags'] or '').split()

        for key, field in QUALITY_FIELDS.get(model, {}).items():
            if str(fields.get(field) or '').strip() == '':
                quality[model][key] += 1
        quality[model]['notes'] += 1

        if word == '':
            empty_word += 1
            continue

        vocab_notes.append({
            'nid': nid, 'mid': mid, 'model': model, 'word': word,
            'reading': normalize_word(fields.get(READING_FIELDS.get(model, ''))),
            'deck': deck, 'tags': tags, 'fields': fields,
            'cards': cards, 'studied': studied, 'mature': mature,
            'max_ivl': max_ivl, 'lapses': lapses,
            'first_ms': first_by_nid.get(nid),
        })

    if empty_word:
        warnings.append('%d 张词汇笔记的词形为空，已跳过' % empty_word)

    word_notes = collections.defaultdict(list)
    word_first = {}
    word_studied = set()
    word_mature = set()
    word_max_ivl = {}
    word_lapses = {}
    word_leech = set()
    word_rank = {}
    word_jlpt = {}
    core_words = collections.defaultdict(set)
    deck_words = collections.defaultdict(set)
    deck_notes = collections.Counter()
    deck_studied = collections.Counter()
    deck_mature = collections.Counter()

    for note in vocab_notes:
        word = note['word']
        word_notes[word].append(note)
        deck_words[note['deck']].add(word)
        deck_notes[note['deck']] += 1
        if note['studied']:
            word_studied.add(word)
            deck_studied[note['deck']] += 1
        if note['mature']:
            word_mature.add(word)
            deck_mature[note['deck']] += 1
        first_ms = note['first_ms']
        if first_ms is not None and note['studied']:
            if word not in word_first or first_ms < word_first[word]:
                word_first[word] = first_ms
        word_max_ivl[word] = max(word_max_ivl.get(word, 0), note['max_ivl'])
        word_lapses[word] = max(word_lapses.get(word, 0), note['lapses'])
        if 'leech' in note['tags']:
            word_leech.add(word)

        rank = _as_int(note['fields'].get('JitenAnimeRank'))
        if rank is not None:
            word_rank[word] = min(word_rank.get(word, rank), rank)

        level = JD.level_from_tags(note['tags'])
        if level:
            band = JD.band_from_tags(note['tags'])
            key = (JD.RANK.get(level, 9), JD.BAND_ORDER.get(band, 9), level, band)
            if word not in word_jlpt or key < word_jlpt[word][0]:
                word_jlpt[word] = (key, level, band)

        for tag in note['tags']:
            match = re.match(r'^jp-core::([1-6])k$', tag)
            if match:
                core_words[match.group(1) + 'k'].add(word)

    all_words = set(word_notes)
    studied_words = set(word_studied)
    unstudied_words = all_words - studied_words
    mature_words = set(word_mature) & studied_words
    young_words = studied_words - mature_words
    undated_studied = studied_words - set(word_first)
    if undated_studied:
        warnings.append('%d 个已学词没有 revlog 首次复习时间' % len(undated_studied))

    first_day = min((_day_key(ms, tz, rollover) for ms in word_first.values()), default=None)
    daily_counts = collections.Counter()
    for word, ms in word_first.items():
        daily_counts[_day_key(ms, tz, rollover)] += 1

    daily = []
    if first_day is not None:
        cumulative = 0
        day = first_day
        while day <= today:
            count = int(daily_counts.get(day, 0))
            cumulative += count
            daily.append({'date': day.isoformat(), 'new_words': count, 'cumulative': cumulative})
            day += datetime.timedelta(days=1)

    weekly_counts = collections.Counter()
    for day, count in daily_counts.items():
        week_start = day - datetime.timedelta(days=day.weekday())
        weekly_counts[week_start] += count
    weekly = []
    if first_day is not None:
        week = first_day - datetime.timedelta(days=first_day.weekday())
        current_week = today - datetime.timedelta(days=today.weekday())
        start_week = max(week, current_week - datetime.timedelta(days=7 * 25))
        while week <= current_week:
            if week >= start_week:
                weekly.append({'week_start': week.isoformat(),
                               'new_words': int(weekly_counts.get(week, 0))})
            week += datetime.timedelta(days=7)

    monthly_counts = collections.Counter()
    for day, count in daily_counts.items():
        monthly_counts[day.strftime('%Y-%m')] += count
    monthly = [{'month': month, 'new_words': int(count)}
               for month, count in sorted(monthly_counts.items())]

    span_days = ((today - first_day).days + 1) if first_day is not None else 0
    windows = []
    for window_id, days in WINDOWS:
        start = today - datetime.timedelta(days=days - 1)
        total = _window_total(daily_counts, start, today)
        covered = min(days, span_days) if span_days > 0 else 0
        per_day = (total / covered) if covered > 0 else 0.0
        windows.append({
            'id': window_id,
            'label': WINDOW_LABELS[window_id],
            'days': days,
            'covered_days': covered,
            'new_words': total,
            'per_day': _round(per_day),
            'per_week': _round(per_day * 7),
            'per_month': _round(per_day * 30),
        })
    by_id = {item['id']: item for item in windows}
    prev_start = today - datetime.timedelta(days=59)
    prev_end = today - datetime.timedelta(days=30)
    current_30 = by_id['30d']['new_words']
    previous_30 = _window_total(daily_counts, prev_start, prev_end)
    trend = {
        'current': current_30,
        'previous': previous_30,
        'delta_pct': _round(100.0 * (current_30 - previous_30) / previous_30)
        if previous_30 > 0 else None,
    }

    by_jiten = collections.defaultdict(lambda: {'all': 0, 'studied': 0, 'mature': 0})
    for word in all_words:
        band = _rank_band(word_rank.get(word))
        by_jiten[band]['all'] += 1
        if word in studied_words:
            by_jiten[band]['studied'] += 1
        if word in mature_words:
            by_jiten[band]['mature'] += 1
    jiten_order = [label for _lo, _hi, label in JITEN_BANDS] + ['未排名']
    by_jiten_rows = [{'band': label, **by_jiten[label]} for label in jiten_order if label in by_jiten]

    by_jlpt = collections.defaultdict(lambda: {'all': 0, 'studied': 0, 'mature': 0})
    for word, (_key, level, band) in word_jlpt.items():
        name = level + ('-' + band if band else '')
        by_jlpt[name]['all'] += 1
        if word in studied_words:
            by_jlpt[name]['studied'] += 1
        if word in mature_words:
            by_jlpt[name]['mature'] += 1
    jlpt_order = []
    for level in JD.LEVELS:
        for band in (None,) + JD.BANDS:
            name = level + ('-' + band if band else '')
            if name in by_jlpt:
                jlpt_order.append(name)
    by_jlpt_rows = [{'level': name, **by_jlpt[name]} for name in jlpt_order]

    core_rows = []
    for band in ('1k', '2k', '3k', '4k', '5k', '6k'):
        words = core_words.get(band, set())
        if not words:
            continue
        core_rows.append({
            'band': band,
            'all': len(words),
            'studied': len(words & studied_words),
            'mature': len(words & mature_words),
        })

    by_deck_rows = []
    for deck in sorted(deck_notes):
        words = deck_words[deck]
        by_deck_rows.append({
            'deck': deck,
            'notes': int(deck_notes[deck]),
            'words': len(words),
            'studied_words': len(words & studied_words),
            'mature_words': len(words & mature_words),
        })

    depth_rows = []
    for lo, hi, label in DEPTH_BANDS:
        count = sum(1 for word in studied_words if lo <= word_max_ivl.get(word, 0) <= hi)
        depth_rows.append({'band': label, 'words': count})

    # 复习留存
    retention = {'all': _retention(con)}
    for days in (7, 30, 90):
        retention['%dd' % days] = _retention(con, since_ms=(now_ts - days * 86400) * 1000)

    # 行为
    days = set()
    hours = [0] * 24
    weekdays = [0] * 7
    total_ms = 0
    reviews = 0
    for row in con.execute('SELECT id, time FROM revlog'):
        ms = int(row['id'])
        day = _day_key(ms, tz, rollover)
        days.add(day)
        local = _local_dt(ms, tz)
        hours[local.hour] += 1
        weekdays[local.weekday()] += 1
        total_ms += int(row['time'] or 0)
        reviews += 1
    days_studied = len(days)
    behavior = {
        'days_studied': days_studied,
        'span_days': span_days,
        'first_day': first_day.isoformat() if first_day else None,
        'current_streak': _streak(days, today),
        'longest_streak': _longest_streak(days),
        'reviews_per_day': _round(reviews / days_studied) if days_studied else 0,
        'minutes_per_day': _round(total_ms / 60000.0 / days_studied) if days_studied else 0,
        'seconds_per_review': _round(total_ms / 1000.0 / reviews) if reviews else 0,
        'hours': hours,
        'weekdays': weekdays,
    }

    # 负荷
    due = due_stats(snap, horizon=14, now=now_ts, base_date=today)
    new_vocab_cards = sum(1 for note in vocab_notes for card in note['cards'] if card['queue'] == 0)

    # 预测
    window_30 = by_id['30d']
    per_day_30d = window_30['per_day'] or 0.0
    # ETA 用未四舍五入的速率算：2 词 / 30 天不能被显示用的 0.07 带偏成 29 天。
    per_day_30d_exact = (window_30['new_words'] / window_30['covered_days']
                         if window_30['covered_days'] > 0 else 0.0)
    clear_days = math.ceil(len(unstudied_words) / per_day_30d_exact) if per_day_30d_exact > 0 else None
    if target is not None and int(target) > len(studied_words):
        next_milestone = int(target)
    else:
        next_milestone = next((value for value in MILESTONES if value > len(studied_words)), None)
    remaining = (next_milestone - len(studied_words)) if next_milestone is not None else None
    eta_days = (math.ceil(remaining / per_day_30d_exact)
                if (remaining is not None and per_day_30d_exact > 0) else None)
    eta_date = (today + datetime.timedelta(days=eta_days)).isoformat() if eta_days is not None else None

    # 弱项：按当前牌组的留存（复习量 >= 100 的牌组）
    deck_retention = []
    for row in con.execute('SELECT c.did AS did, COUNT(*) AS n, SUM(r.ease=1) AS again '
                           'FROM revlog r JOIN cards c ON c.id = r.cid GROUP BY c.did'):
        n = int(row['n'] or 0)
        if n < 100:
            continue
        again = int(row['again'] or 0)
        deck_retention.append({
            'deck': decks.get(int(row['did']), '未知牌组'),
            'reviews': n,
            'again': again,
            'rate': _pct(n - again, n),
        })
    deck_retention.sort(key=lambda item: (item['rate'], -item['reviews']))
    leech_words = []
    for word, lapses in word_lapses.items():
        if lapses >= 8 or word in word_leech:
            notes = word_notes.get(word, [])
            reading = notes[0]['reading'] if notes else ''
            deck = notes[0]['deck'] if notes else ''
            leech_words.append({
                'word': word,
                'reading': reading,
                'lapses': lapses,
                'deck': deck,
                'mature': word in mature_words,
            })
    leech_words.sort(key=lambda item: (-item['lapses'], item['word']))
    leech_words = leech_words[:20]

    # 语法 / 例句 / 专有名词
    grammar_notes = []
    if grammar_mid is not None:
        grammar_notes = con.execute('SELECT id, tags, flds FROM notes WHERE mid=?', (grammar_mid,)).fetchall()
    grammar_by_level = collections.Counter()
    grammar_studied_by_level = collections.Counter()
    grammar_total = 0
    grammar_studied = 0
    for row in grammar_notes:
        grammar_total += 1
        level = '?'
        for tag in (row['tags'] or '').split():
            if tag.startswith('日本語表現文型::N'):
                level = tag.split('::', 1)[1]
                break
        cards = cards_by_nid.get(int(row['id']), [])
        studied = any(card['reps'] > 0 for card in cards)
        grammar_by_level[level] += 1
        if studied:
            grammar_studied += 1
            grammar_studied_by_level[level] += 1
    grammar_rows = [{'level': level,
                     'total': grammar_by_level[level],
                     'studied': grammar_studied_by_level[level]}
                    for level in ('N5', 'N4', 'N3', 'N2', 'N1', '?') if level in grammar_by_level]

    proper_notes = []
    if proper_mid is not None:
        proper_notes = con.execute('SELECT id FROM notes WHERE mid=?', (proper_mid,)).fetchall()
    proper_studied = sum(1 for row in proper_notes
                         if any(card['reps'] > 0 for card in cards_by_nid.get(int(row['id']), [])))

    example_total = 0
    example_studied = 0
    for cards in cards_by_nid.values():
        for card in cards:
            deck = decks.get(card['did'], '')
            if deck == JD.DECK_EXAMPLE or deck.endswith('::2-例句') or deck == '2-例句':
                example_total += 1
                if card['reps'] > 0:
                    example_studied += 1

    # 数据质量汇总
    quality_rows = []
    missing = collections.Counter()
    for model in VOCAB_MODELS:
        counter = quality.get(model, collections.Counter())
        notes_count = int(counter.get('notes', 0))
        if notes_count == 0:
            continue
        row = {'model': model, 'notes': notes_count}
        for key in ('reading', 'meaning', 'example', 'audio', 'note', 'jiten'):
            row['missing_' + key] = int(counter.get(key, 0))
            missing[key] += int(counter.get(key, 0))
        quality_rows.append(row)

    vocab_total = len(all_words)
    vocabulary = {
        'all_words': vocab_total,
        'studied_words': len(studied_words),
        'unstudied_words': len(unstudied_words),
        'mature_words': len(mature_words),
        'young_words': len(young_words),
        'notes_total': len(vocab_notes),
        'notes_studied': sum(1 for note in vocab_notes if note['studied']),
        'duplicate_words': sum(1 for notes in word_notes.values() if len(notes) > 1),
        'max_notes_per_word': max((len(notes) for notes in word_notes.values()), default=0),
        'by_deck': by_deck_rows,
        'by_jiten_band': by_jiten_rows,
        'by_jlpt': by_jlpt_rows,
        'by_core_band': core_rows,
        'maturity_depth': depth_rows,
        'proper_nouns': {'notes': len(proper_notes), 'studied_notes': proper_studied},
        'undated_studied_words': len(undated_studied),
    }

    info = provenance(snap)
    data = {
        'source': source,
        'collection': collection_path or (WSP.LIVE_COLLECTION if source == 'live' else None),
        'collection_mtime': collection_mtime or (live_mtime() if source == 'live' else None),
        'data_through': info['latest_review'],
        'data_through_ms': info['latest_review_ms'],
        'first_review': first_day.isoformat() if first_day else None,
        'days_since_first_review': span_days,
        'cards': info['cards'],
        'notes': int(con.execute('SELECT COUNT(*) FROM notes').fetchone()[0]),
        'reviews': info['reviews'],
        'warnings': warnings,
    }

    definition = {
        'vocabulary_models': list(VOCAB_MODELS),
        'word_fields': dict(WORD_FIELDS),
        'normalization': 'NFKC + strip',
        'studied': 'cards.reps > 0（至少复习过一次）',
        'mature': 'card type=2 且 ivl>=21',
        'dedupe': '同一词形只算一次；多张卡取最早的首次复习日',
        'day_rule': 'Anki rollover %d:00 + 固定 UTC%+03d:%02d' % (
            rollover, offset_minutes // 60, abs(offset_minutes) % 60),
        'window_rule': '含今天的最近 N 天；有效天数 = min(N, 有记录以来的天数)',
        'retention': '非 Again 的复习占比（含学习卡）',
        'due_rule': 'Anki col.crt 相对天数口径（anki_stats.due_stats 重算）',
    }

    profile = {
        'schema': SCHEMA,
        'tool': TOOL,
        'generated_at': now.isoformat(timespec='seconds'),
        'data': data,
        'definitions': definition,
        'vocabulary': vocabulary,
        'speed': {
            'daily': daily,
            'weekly': weekly,
            'monthly': monthly,
            'windows': windows,
            'trend_30d': trend,
        },
        'retention': retention,
        'behavior': behavior,
        'load': {
            'due_today': due['due_today'],
            'overdue_7d': due['overdue_7d'],
            'learning': due['learning'],
            'new_cards': due['new'],
            'future': due['future'],
            'future_total': due['future_total'],
            'new_vocab_words': len(unstudied_words),
            'new_vocab_cards': new_vocab_cards,
        },
        'forecast': {
            'per_day_30d': per_day_30d,
            'clear_backlog_days': clear_days,
            'next_milestone': next_milestone,
            'remaining_to_milestone': remaining,
            'milestone_eta_days': eta_days,
            'milestone_eta_date': eta_date,
        },
        'weak': {
            'decks': deck_retention[:5],
            'leech_words': leech_words,
        },
        'grammar': {
            'points_total': grammar_total,
            'points_studied': grammar_studied,
            'by_level': grammar_rows,
        },
        'example_cards': {'total': example_total, 'studied': example_studied},
        'quality': {
            'missing_reading': int(missing['reading']),
            'missing_meaning': int(missing['meaning']),
            'missing_example': int(missing['example']),
            'missing_audio': int(missing['audio']),
            'missing_ainote': int(quality.get('Japanese Vocabulary', {}).get('note', 0)),
            'missing_jiten': int(missing['jiten']),
            'by_model': quality_rows,
        },
        'artifacts': {},
    }
    return profile


# ---------------------------------------------------------------------------
# Markdown 报告
# ---------------------------------------------------------------------------
def _table(headers, rows):
    lines = ['| ' + ' | '.join(headers) + ' |',
             '|' + '|'.join(['---'] * len(headers)) + '|']
    for row in rows:
        lines.append('| ' + ' | '.join(str(cell) for cell in row) + ' |')
    return '\n'.join(lines)


def _summary_lines(profile):
    vocab = profile['vocabulary']
    speed = profile['speed']
    retention = profile['retention']
    load = profile['load']
    forecast = profile['forecast']
    studied = vocab['studied_words']
    lines = []
    lines.append('- 已学去重词汇 **%s** / 卡组总词库 **%s**；未学 **%s**，其中成熟词 **%s**（占已学 %s）。'
                 % (_fmt_int(studied), _fmt_int(vocab['all_words']),
                    _fmt_int(vocab['unstudied_words']), _fmt_int(vocab['mature_words']),
                    _fmt_pct(_pct(vocab['mature_words'], studied))))
    window_30 = next((item for item in speed['windows'] if item['id'] == '30d'), None)
    if window_30 is not None:
        delta = speed['trend_30d'].get('delta_pct')
        trend = '持平' if delta is None else ('%+.1f%%' % delta)
        lines.append('- 近 30 天新增 **%s** 词（日均 **%.2f**，周均 **%.2f**）；较前 30 天 %s。'
                     % (_fmt_int(window_30['new_words']), window_30['per_day'],
                        window_30['per_week'], trend))
    if retention['all']['reviews']:
        lines.append('- 全期留存 **%s**（%s 次复习）；30 天留存 **%s**。'
                     % (_fmt_pct(retention['all']['rate']), _fmt_int(retention['all']['reviews']),
                        _fmt_pct(retention['30d']['rate'])))
    lines.append('- 今日到期 **%s**；词汇新词积压 **%s**；按近 30 天速度清空约 **%s** 天。'
                 % (_fmt_int(load['due_today']), _fmt_int(load['new_vocab_words']),
                    _fmt_int(forecast['clear_backlog_days']) if forecast['clear_backlog_days'] is not None else '—'))
    if forecast['next_milestone'] is not None:
        lines.append('- 下一词汇里程碑 **%s**：还差 **%s** 词；按近 30 天速度约 **%s** 天（%s）。'
                     % (_fmt_int(forecast['next_milestone']),
                        _fmt_int(forecast['remaining_to_milestone']),
                        _fmt_int(forecast['milestone_eta_days']) if forecast['milestone_eta_days'] is not None else '—',
                        forecast['milestone_eta_date'] or '—'))
    quality = profile['quality']
    lines.append('- 数据质量：缺读音 %s、缺释义 %s、缺例句 %s、缺音频 %s、缺 AINote/讲解 %s、缺 Jiten 排名 %s。'
                 % tuple(_fmt_int(quality[key]) for key in
                         ('missing_reading', 'missing_meaning', 'missing_example',
                          'missing_audio', 'missing_ainote', 'missing_jiten')))
    return lines


def render_markdown(profile):
    data = profile['data']
    vocab = profile['vocabulary']
    speed = profile['speed']
    retention = profile['retention']
    behavior = profile['behavior']
    load = profile['load']
    forecast = profile['forecast']
    weak = profile['weak']
    grammar = profile['grammar']
    example = profile['example_cards']
    quality = profile['quality']
    artifacts = profile.get('artifacts') or {}

    lines = []
    title_date = (profile.get('generated_at') or '')[:10] or (data.get('data_through') or '')[:10] or '—'
    lines.append('# 日语学习分析报告（%s）' % title_date)
    lines.append('')
    lines.append('> 生成时间：%s ｜ 数据截至：%s ｜ 数据源：%s ｜ schema：%s'
                 % (profile.get('generated_at', '—'), data.get('data_through', '—'),
                    'live 收藏' if data.get('source') == 'live' else '指定库（历史）',
                    profile.get('schema')))
    if artifacts.get('json'):
        lines.append('> 配套 JSON：`%s`' % artifacts['json'])
    lines.append('')
    lines.append('## 一、结论摘要')
    lines.append('')
    lines.extend(_summary_lines(profile))
    lines.append('')
    lines.append('## 二、词汇规模（去重）')
    lines.append('')
    lines.append(_table(['指标', '数值', '说明'], [
        ['已学词汇量（去重）', _fmt_int(vocab['studied_words']), '至少复习过一次的词形'],
        ['卡组总词库（去重）', _fmt_int(vocab['all_words']), '词汇牌组里所有词形'],
        ['未学（去重）', _fmt_int(vocab['unstudied_words']), '还没复习过'],
        ['成熟词（去重）', _fmt_int(vocab['mature_words']), '任一卡 type=2 且 ivl≥21'],
        ['年轻词（去重）', _fmt_int(vocab['young_words']), '已学但未成熟'],
        ['词汇笔记', _fmt_int(vocab['notes_total']), '去重前'],
        ['已学词汇笔记', _fmt_int(vocab['notes_studied']), '去重前'],
        ['重复词形', _fmt_int(vocab['duplicate_words']), '同一词形有 2–%d 张笔记' % vocab['max_notes_per_word']],
        ['专有名词（不计入）', _fmt_int(vocab['proper_nouns']['notes']), '已学 %s' % _fmt_int(vocab['proper_nouns']['studied_notes'])],
    ]))
    lines.append('')
    lines.append('> 去重口径：%s 张词汇笔记 → **%s** 个词形；同一词形只算一次，多张卡取最早的首次复习日。'
                 % (_fmt_int(vocab['notes_total']), _fmt_int(vocab['all_words'])))
    lines.append('')
    lines.append('### 按牌组')
    lines.append('')
    rows = [[item['deck'], _fmt_int(item['notes']), _fmt_int(item['words']),
             _fmt_int(item['studied_words']), _fmt_int(item['mature_words'])]
            for item in vocab['by_deck']]
    lines.append(_table(['牌组', '笔记', '词形', '已学', '成熟'], rows))
    lines.append('')
    lines.append('### 按 Jiten 动漫频段')
    lines.append('')
    lines.append(_table(['频段', '全部', '已学', '成熟'],
                        [[item['band'], _fmt_int(item['all']), _fmt_int(item['studied']),
                          _fmt_int(item['mature'])] for item in vocab['by_jiten_band']]))
    lines.append('')
    lines.append('### 按 JLPT 级别（考级词标签）')
    lines.append('')
    lines.append(_table(['级别', '全部', '已学', '成熟'],
                        [[item['level'], _fmt_int(item['all']), _fmt_int(item['studied']),
                          _fmt_int(item['mature'])] for item in vocab['by_jlpt']]))
    lines.append('')
    lines.append('### 核心 6,000 词覆盖（jp-core 标签）')
    lines.append('')
    lines.append(_table(['频段', '全部', '已学', '成熟'],
                        [[item['band'], _fmt_int(item['all']), _fmt_int(item['studied']),
                          _fmt_int(item['mature'])] for item in vocab['by_core_band']]))
    lines.append('')
    lines.append('### 成熟度深度（按最大间隔）')
    lines.append('')
    lines.append(_table(['间隔', '已学词数'],
                        [[item['band'], _fmt_int(item['words'])] for item in vocab['maturity_depth']]))
    lines.append('')
    lines.append('## 三、学习速度与增长')
    lines.append('')
    lines.append(_table(['窗口', '窗口总新增', '有效天数', '日均', '周均', '月均'],
                        [[item['label'], _fmt_int(item['new_words']), _fmt_int(item['covered_days']),
                          '%.2f' % item['per_day'], '%.2f' % item['per_week'], '%.2f' % item['per_month']]
                         for item in speed['windows']]))
    lines.append('')
    lines.append('> 短窗口噪声大；一年窗口只有 %d 天数据时按有效天数算，不拿 365 硬除。'
                 % data.get('days_since_first_review', 0))
    lines.append('')
    lines.append('### 最近 12 个月新增')
    lines.append('')
    lines.append(_table(['月份', '新增词数'],
                        [[item['month'], _fmt_int(item['new_words'])] for item in speed['monthly']]))
    lines.append('')
    lines.append('### 最近 30 天每日新增')
    lines.append('')
    tail = speed['daily'][-30:]
    lines.append('```text')
    for item in tail:
        lines.append('%s  %d' % (item['date'], item['new_words']))
    lines.append('```')
    lines.append('')
    lines.append('## 四、记忆质量')
    lines.append('')
    lines.append(_table(['窗口', '复习次数', 'Again', '留存率'], [
        ['全期', _fmt_int(retention['all']['reviews']), _fmt_int(retention['all']['again']),
         _fmt_pct(retention['all']['rate'])],
        ['7 天', _fmt_int(retention['7d']['reviews']), _fmt_int(retention['7d']['again']),
         _fmt_pct(retention['7d']['rate'])],
        ['30 天', _fmt_int(retention['30d']['reviews']), _fmt_int(retention['30d']['again']),
         _fmt_pct(retention['30d']['rate'])],
        ['90 天', _fmt_int(retention['90d']['reviews']), _fmt_int(retention['90d']['again']),
         _fmt_pct(retention['90d']['rate'])],
    ]))
    lines.append('')
    lines.append('> 留存 = 非 Again 的复习占比，含学习卡；不是「首次答对率」。')
    lines.append('')
    lines.append('## 五、学习行为')
    lines.append('')
    lines.append(_table(['指标', '数值'], [
        ['学习天数', _fmt_int(behavior['days_studied'])],
        ['当前连续', '%s 天' % _fmt_int(behavior['current_streak'])],
        ['最长连续', '%s 天' % _fmt_int(behavior['longest_streak'])],
        ['学习日日均复习', '%.1f 次' % behavior['reviews_per_day']],
        ['学习日日均时长', '%.1f 分钟' % behavior['minutes_per_day']],
        ['单次复习', '%.1f 秒' % behavior['seconds_per_review']],
    ]))
    lines.append('')
    buckets = []
    for start in range(0, 24, 4):
        chunks = behavior['hours'][start:start + 4]
        buckets.append(['%02d–%02d 时' % (start, start + 3), _fmt_int(sum(chunks))])
    lines.append(_table(['时段', '复习次数'], buckets))
    lines.append('')
    lines.append(_table(['星期', '复习次数'],
                        [[WEEKDAY_LABELS[i], _fmt_int(behavior['weekdays'][i])] for i in range(7)]))
    lines.append('')
    lines.append('## 六、负荷与预测')
    lines.append('')
    lines.append(_table(['指标', '数值'], [
        ['今日到期', _fmt_int(load['due_today'])],
        ['逾期 >7 天', _fmt_int(load['overdue_7d'])],
        ['学习中', _fmt_int(load['learning'])],
        ['新卡（全库）', _fmt_int(load['new_cards'])],
        ['词汇新词积压（去重）', _fmt_int(load['new_vocab_words'])],
        ['词汇新卡', _fmt_int(load['new_vocab_cards'])],
        ['未来 14 天到期合计', _fmt_int(load['future_total'])],
        ['按近 30 天速度清空积压', ('%s 天' % _fmt_int(forecast['clear_backlog_days']))
         if forecast['clear_backlog_days'] is not None else '—'],
    ]))
    lines.append('')
    if load['future']:
        lines.append(_table(['日期', '到期'],
                            [[item['date'], _fmt_int(item['n'])] for item in load['future']]))
        lines.append('')
    lines.append('## 七、弱项与数据质量')
    lines.append('')
    if weak['decks']:
        lines.append('### 牌组留存（复习量 ≥100，最低的 5 个）')
        lines.append('')
        lines.append(_table(['牌组', '复习', '留存'],
                            [[item['deck'], _fmt_int(item['reviews']), _fmt_pct(item['rate'])]
                             for item in weak['decks']]))
        lines.append('')
    if weak['leech_words']:
        lines.append('### 高 lapse / leech 词（Top %d）' % len(weak['leech_words']))
        lines.append('')
        lines.append(_table(['词形', '读音', 'lapses', '牌组', '成熟'],
                            [[item['word'], item['reading'] or '—', _fmt_int(item['lapses']),
                              item['deck'], '是' if item['mature'] else '否']
                             for item in weak['leech_words']]))
        lines.append('')
    lines.append('### 数据质量')
    lines.append('')
    lines.append(_table(['模型', '笔记', '缺读音', '缺释义', '缺例句', '缺音频', '缺讲解', '缺 Jiten'],
                        [[item['model'], _fmt_int(item['notes']), _fmt_int(item['missing_reading']),
                          _fmt_int(item['missing_meaning']), _fmt_int(item['missing_example']),
                          _fmt_int(item['missing_audio']), _fmt_int(item['missing_note']),
                          _fmt_int(item['missing_jiten'])] for item in quality['by_model']]))
    lines.append('')
    lines.append('## 八、语法与例句')
    lines.append('')
    lines.append('- 语法点：**%s** 个，已学 **%s** 个。'
                 % (_fmt_int(grammar['points_total']), _fmt_int(grammar['points_studied'])))
    lines.append('- `2-例句` 卡片：**%s** 张，已学 **%s** 张。'
                 % (_fmt_int(example['total']), _fmt_int(example['studied'])))
    if grammar['by_level']:
        lines.append('')
        lines.append(_table(['级别', '语法点', '已学'],
                            [[item['level'], _fmt_int(item['total']), _fmt_int(item['studied'])]
                             for item in grammar['by_level']]))
    lines.append('')
    lines.append('## 九、口径与定义')
    lines.append('')
    for key, value in profile['definitions'].items():
        lines.append('- **%s**：%s' % (key, value))
    if data.get('warnings'):
        lines.append('')
        lines.append('数据提示：')
        for warning in data['warnings']:
            lines.append('- %s' % warning)
    lines.append('')
    lines.append('## 十、给 AI 的分析提示')
    lines.append('')
    lines.append('把本文件（以及 `%s`）交给 AI 时，建议让它回答：' % (artifacts.get('json') or '配套 JSON'))
    lines.append('')
    lines.append('1. 词汇增长速度最近 30/90 天是加速、放缓还是持平？短窗口是否被某几天拉高？')
    lines.append('2. 已学词汇在 JLPT / Jiten / jp-core 上的分布，和当前学习材料难度是否匹配？')
    lines.append('3. 留存率、成熟词比例、lapse/leech 是否指向具体的记忆薄弱区？')
    lines.append('4. 学习时段、单次复习耗时、到期负荷是否可持续？是否需要调整每日新词量？')
    lines.append('5. 新词积压与里程碑 ETA 只是按当前速度的线性外推，哪些因素会让它失真？')
    lines.append('6. 数据质量（缺音频/例句/讲解）会怎样影响上面结论的可信度？')
    lines.append('')
    lines.append('注意：不要把「卡组总词库」当成「已掌握词汇量」；不要把「已学」当成「成熟」；'
                 '留存含学习卡；到期/负荷是 Anki `col.crt` 口径；这是快照，不是实时。')
    lines.append('')
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# 写报告 / CLI
# ---------------------------------------------------------------------------
def write_report(profile, out_dir=None, now=None):
    """写 daily + latest 两份 JSON/Markdown；返回 artifacts（相对工作区、正斜杠）。"""
    out_dir = out_dir or REPORT_DIR
    os.makedirs(out_dir, exist_ok=True)
    generated = profile.get('generated_at') or datetime.datetime.now().isoformat(timespec='seconds')
    day = generated[:10]
    json_path = os.path.join(out_dir, 'study-%s.json' % day)
    md_path = os.path.join(out_dir, 'study-%s.md' % day)
    latest_json = os.path.join(out_dir, 'study-latest.json')
    latest_md = os.path.join(out_dir, 'study-latest.md')
    rel = lambda path: os.path.relpath(path, WSP.ROOT).replace('\\', '/')
    profile['artifacts'] = {
        'json': rel(json_path),
        'md': rel(md_path),
        'latest_json': rel(latest_json),
        'latest_md': rel(latest_md),
    }
    textio.dump_json(profile, json_path, indent=1)
    markdown = render_markdown(profile)
    textio.write_text(md_path, markdown, newline='\n')
    textio.dump_json(profile, latest_json, indent=1)
    textio.write_text(latest_md, markdown, newline='\n')
    return profile['artifacts']


def _open_snapshot(args):
    if args.db:
        return AK.Snapshot.open(path=args.db)
    return AK.Snapshot.open(live_copy=True)


def _make_profile(args):
    source = 'snapshot' if args.db else 'live'
    collection_mtime = None
    collection_path = None
    if args.db:
        collection_path = os.path.abspath(args.db)
        try:
            collection_mtime = datetime.datetime.fromtimestamp(
                os.path.getmtime(collection_path)).isoformat(timespec='seconds')
        except OSError:
            collection_mtime = None
    with _open_snapshot(args) as snap:
        return compute_profile(
            snap,
            offset_minutes=args.offset_minutes,
            rollover=args.rollover,
            target=args.target,
            source=source,
            collection_path=collection_path,
            collection_mtime=collection_mtime,
        )


def _print_summary(profile):
    data = profile['data']
    vocab = profile['vocabulary']
    speed = profile['speed']
    retention = profile['retention']
    load = profile['load']
    by_id = {item['id']: item for item in speed['windows']}
    lines = [
        '学习分析（%s）' % ('live 收藏' if data.get('source') == 'live' else '指定库'),
        '数据截至 %s · %s 张 / %s 次复习' % (
            data.get('data_through') or '—', _fmt_int(data.get('cards')), _fmt_int(data.get('reviews'))),
        '词汇：已学 %s / 总词库 %s（未学 %s，成熟 %s，重复词形 %s）' % (
            _fmt_int(vocab['studied_words']), _fmt_int(vocab['all_words']),
            _fmt_int(vocab['unstudied_words']), _fmt_int(vocab['mature_words']),
            _fmt_int(vocab['duplicate_words'])),
        '速度：近 30 天 %s（%.2f/天） · 近 7 天 %s（%.2f/天）' % (
            _fmt_int(by_id['30d']['new_words']), by_id['30d']['per_day'],
            _fmt_int(by_id['7d']['new_words']), by_id['7d']['per_day']),
        '留存：全期 %s · 30 天 %s' % (
            _fmt_pct(retention['all']['rate']), _fmt_pct(retention['30d']['rate'])),
        '负荷：今日到期 %s · 词汇新词积压 %s' % (
            _fmt_int(load['due_today']), _fmt_int(load['new_vocab_words'])),
    ]
    if vocab['notes_total'] != vocab['all_words']:
        lines.append('去重：%s 张词汇笔记 → %s 个词形' % (
            _fmt_int(vocab['notes_total']), _fmt_int(vocab['all_words'])))
    return '\n'.join(lines)


def cmd_stats(args):
    profile = _make_profile(args)
    body = json.dumps(profile, ensure_ascii=False, indent=1)
    if args.out:
        textio.dump_json(profile, args.out, indent=1)
        textio.warn('已写入 %s' % args.out)
    if args.json:
        print(body)
    else:
        print(_print_summary(profile))
    return 0


def cmd_report(args):
    profile = _make_profile(args)
    artifacts = write_report(profile, out_dir=args.out_dir)
    if args.json:
        print(json.dumps({'ok': True, 'generated_at': profile['generated_at'],
                          'profile': profile, 'artifacts': artifacts},
                         ensure_ascii=False, indent=1))
    else:
        print(_print_summary(profile))
        print('')
        print('报告：%s' % artifacts['md'])
        print('JSON：%s' % artifacts['json'])
        print('最新：%s' % artifacts['latest_md'])
    return 0


def _common(p):
    p.add_argument('--db', help='指定一个 collection.anki2（历史快照/备份副本，只读）；省略=live 收藏')
    p.add_argument('--json', action='store_true', help='输出机器可读 JSON')
    p.add_argument('--target', type=int, help='词汇里程碑（默认自动取下一个 3k/4k/…）')
    p.add_argument('--offset-minutes', type=int, help='固定时区偏移（默认读收藏 creationOffset）')
    p.add_argument('--rollover', type=int, help='Anki 换日小时（默认读收藏 rollover，通常 4）')


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='学习分析（只读）：去重词汇量、学习速度、留存、负荷与一键报告')
    sub = parser.add_subparsers(dest='cmd')

    stats = sub.add_parser('stats', help='只算不写文件')
    _common(stats)
    stats.add_argument('--out', help='把 profile JSON 写到这个路径')
    stats.set_defaults(func=cmd_stats)

    report = sub.add_parser('report', help='算完并写 Markdown + JSON 报告')
    _common(report)
    report.add_argument('--out-dir', default=REPORT_DIR, help='报告目录（默认 output/reports/study）')
    report.set_defaults(func=cmd_report)

    args = parser.parse_args(argv)
    if not getattr(args, 'func', None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except AK.SnapshotError as exc:
        textio.warn('读收藏失败：%s' % exc)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
