# -*- coding: utf-8 -*-
"""共享的只读 Anki 统计口径：数据时效 + 到期/负荷。

从 ``code/analysis/ankir.py`` 提取，供 ankiR 入口与学习分析（study_profile.py）
共用同一份算法。这里**没有任何写库路径**，只读 ``anki_api.Snapshot``。

口径提醒（见 docs/anki-library.md 与技能 jp-anki-r-analysis）：
Anki 复习卡的 ``due`` 是「距收藏创建日 col.crt 的天数」，不是 1970 起的绝对
天数。ankiR 自带的那套 due/overdue/forecast 在本库全是错的；本模块按 Anki
自己的算法重算，是报告里唯一可信的到期来源。
"""
from __future__ import annotations

import datetime
import os
import time

import paths as WSP


def fmt_ms(ms):
    """epoch 毫秒 → 本地 ``YYYY-MM-DD HH:MM``；没有记录时给一句人话。"""
    if not ms:
        return '(无复习记录)'
    return datetime.datetime.fromtimestamp(ms / 1000).strftime('%Y-%m-%d %H:%M')


def live_mtime(collection=None):
    """live 收藏（含 -wal）最后落盘时间，只用来提示「磁盘上的数据有多新」。"""
    newest = 0.0
    base = collection or WSP.LIVE_COLLECTION
    for suf in ('', '-wal', '-shm'):
        path = base + suf
        if os.path.exists(path):
            newest = max(newest, os.path.getmtime(path))
    return datetime.datetime.fromtimestamp(newest).strftime('%Y-%m-%d %H:%M') if newest else '?'


def provenance(snap):
    """从只读副本里读「数据到哪儿了」：最新一次复习、复习总数、卡数。

    报告里的「数据截至」就用这个，不用文件时间——文件可能被 Anki 后台改而内容没变。
    """
    row = snap.con.execute('SELECT MAX(id), COUNT(*) FROM revlog').fetchone()
    latest_ms = int(row[0] or 0)
    cards = int(snap.con.execute('SELECT COUNT(*) FROM cards').fetchone()[0])
    return {
        'latest_review_ms': latest_ms,
        'latest_review': fmt_ms(latest_ms),
        'reviews': int(row[1] or 0),
        'cards': cards,
    }


def due_stats(snap, horizon=14, now=None, base_date=None):
    """**正确的**到期/负荷口径（Anki ``col.crt`` 相对天数）。

    :param snap: ``anki_api.Snapshot``
    :param horizon: 往后看多少天（默认 14）
    :param now: 可选，测试用固定时间戳（秒）；默认当前时间
    :param base_date: 可选，测试用「今天」的日历日期；默认本机今天
    """
    con = snap.con
    crt = int(con.execute('SELECT crt FROM col').fetchone()[0])
    now = int(time.time() if now is None else now)
    today = (now - crt) // 86400

    def count(sql, params=()):
        return int(con.execute(sql, params).fetchone()[0])

    due_today = count('SELECT COUNT(*) FROM cards WHERE queue=2 AND due<=?', (today,))
    overdue7 = count('SELECT COUNT(*) FROM cards WHERE queue=2 AND due<=?', (today - 7,))
    learning = count('SELECT COUNT(*) FROM cards WHERE queue IN (1,3) AND due<=?', (now,))
    new = count('SELECT COUNT(*) FROM cards WHERE queue=0')
    rows = con.execute('SELECT due, COUNT(*) FROM cards WHERE queue=2 AND due>? AND due<=? '
                       'GROUP BY due ORDER BY due', (today, today + horizon)).fetchall()
    base = base_date or datetime.date.today()
    future = [{'date': (base + datetime.timedelta(days=int(d) - today)).isoformat(),
               'day': int(d), 'n': int(n)} for d, n in rows]
    return {'crt': crt, 'today': today, 'due_today': due_today, 'overdue_7d': overdue7,
            'learning': learning, 'new': new, 'future': future,
            'future_total': sum(x['n'] for x in future)}
