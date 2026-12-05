# -*- coding: utf-8 -*-
"""新卡位置 = ``JitenAnimeRank`` 数字（素材生词 / 高频日语单词 6000 / 考级词汇）。

口径（2026-10-15/16 定；2026-12-01 从「只排素材生词」扩到 core6000 与考级词汇）：
数字越小＝动漫词频越高＝越早学到。

为什么非得在 Anki 内部做：AnkiConnect（这个分支）把 ``due``/``type``/``queue``
列为 protected —— ``setSpecificValueOfCard`` 只允许 factor/ivl/reps/lapses/did/flags，
写 ``due`` 报 ``Use native scheduling commands for protected state``
（源码 ``legacy.py`` 的 ``expert_card`` 白名单）；而新版 Anki 的新卡队列又没有
「按字段排序」选项，只看位置。所以位置只能在这里（Anki 进程内）直接写。

行为
----
* 只动 ``is:new`` 的卡（新卡的 ``due`` 就是队列位置）；学习/复习中的卡一律不碰。
* 位置 = ``int(JitenAnimeRank 字段)``；字段空/非数字 → 999999（自然排最后）。
* 幂等：只改不一致的卡；全部一致时只读不写。
* 三个牌组共用同一个 JAR 标尺，所以在父牌组里一起学时也能按词频交错出卡。
* 每次启动 Anki（profile 打开）静默跑一遍；也可用 工具 →「按 JitenAnimeRank
  重排新卡位置」手动跑（会弹结果，含回读校验）。
* 真正改位置前先把旧位置存进同目录 ``due_backup.json``，工具菜单里的
  「撤销上次 JitenAnimeRank 重排」可一次性写回去。
* 改哪些牌组/字段、是否自动跑，见同目录 ``config.json``。

实现
----
* 读：一条 ``cards join notes`` 的批量查询（每次启动都跑，所以必须便宜）。
* 写：``executemany`` 批量改 ``cards.due``；批量路径失败则逐张退回 ORM。
* 两条快路径任一抛错，整体退回旧版逐张 ORM 路径，行为不变只是慢。

回退：位置只是排序键，改回去不影响任何学习进度；插件从不改字段本身。
真要反悔：工具菜单 →「撤销上次 JitenAnimeRank 重排」。
"""
import json
import os
import time

from aqt import mw, gui_hooks
from aqt.qt import QAction
from aqt.utils import showInfo

DEFAULT_DECKS = [
    '0-日本语学习::0-词汇::0-素材生词',
    '0-日本语学习::0-词汇::1-高频日语单词 6000',
    '0-日本语学习::0-词汇::2-考级词汇',
]
DEFAULT_FIELD = 'JitenAnimeRank'
NO_RANK = 999999
MENU_LABEL = '按 JitenAnimeRank 重排新卡位置'
MENU_UNDO = '撤销上次 JitenAnimeRank 重排'
BACKUP_NAME = 'due_backup.json'
# 词形字段：Japanese Vocabulary 用 Word，eggrolls-JLPT10k 用 VocabKanji（只用于报样例）
WORD_FIELDS = ('Word', 'VocabKanji', 'Vocab')
CHUNK = 400
SEP = '\x1f'


def _cfg():
    try:
        c = mw.addonManager.getConfig(__name__) or {}
    except Exception:                                   # noqa: BLE001
        c = {}
    decks = c.get('decks') or DEFAULT_DECKS
    if isinstance(decks, str):
        decks = [decks]
    return {'decks': list(decks),
            'field': c.get('field') or DEFAULT_FIELD,
            'autoRun': bool(c.get('autoRun', True))}


def _position(note, field):
    """这张笔记该排的位置＝字段数字；空/非数字 → 999999。"""
    try:
        raw = note[field]
    except Exception:                                   # noqa: BLE001
        return NO_RANK
    return _pos_of(raw)


def _pos_of(raw):
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return NO_RANK


def _deck_ids(col, decks):
    ids, missing = [], []
    for deck in decks:
        try:
            d = col.decks.by_name(deck)
        except Exception:                               # noqa: BLE001
            d = None
        if not d:
            missing.append(deck)
            continue
        ids.append(d['id'])
    return ids, missing


# ---------------------------------------------------------------- 快路径：批量

def _model_index(col, mid, cache):
    """mid → (字段名列表)。取不到就当空。"""
    if mid not in cache:
        names = []
        try:
            model = col.models.get(mid)
            if model:
                names = [f['name'] for f in model['flds']]
        except Exception:                               # noqa: BLE001
            names = []
        cache[mid] = names
    return cache[mid]


def _read_bulk(col, cids, field):
    """批量读回 (card_id, due, 词形, 位置)。任何异常都往上抛，由调用方退回慢路径。"""
    cache = {}
    rows = []
    for i in range(0, len(cids), CHUNK):
        part = cids[i:i + CHUNK]
        sql = ('select c.id, c.due, n.mid, n.flds from cards c '
               'join notes n on n.id = c.nid where c.id in (%s)'
               % ','.join('?' * len(part)))
        for cid, due, mid, flds in col.db.all(sql, *part):
            names = _model_index(col, mid, cache)
            vals = (flds or '').split(SEP)
            raw = ''
            if field in names:
                k = names.index(field)
                if k < len(vals):
                    raw = vals[k]
            word = ''
            for wf in WORD_FIELDS:
                if wf in names:
                    k = names.index(wf)
                    if k < len(vals):
                        word = vals[k]
                        break
            rows.append((cid, due, word, _pos_of(raw)))
    return rows


def _write_bulk(col, pairs):
    """pairs = [(card_id, pos)]；失败返回 False。"""
    if not pairs:
        return True
    try:
        for i in range(0, len(pairs), CHUNK):
            part = [(pos, cid) for cid, pos in pairs[i:i + CHUNK]]
            col.db.executemany('update cards set due=? where id=?', part)
        try:
            col.db.commit()
        except Exception:                               # noqa: BLE001
            pass
        return True
    except Exception:                                   # noqa: BLE001
        return False


def reorder_fast(col, cfg):
    field = cfg['field']
    stats = {'total': 0, 'changed': 0, 'missing_decks': [], 'failed': 0,
             'verify_bad': 0, 'samples': [], 'by_deck': {}, 'old': []}
    ids, missing = _deck_ids(col, cfg['decks'])
    stats['missing_decks'] = list(missing)
    per_deck = []
    for deck, did in zip([d for d in cfg['decks'] if d not in missing], ids):
        try:
            cids = col.find_cards('did:%d is:new' % did)
        except Exception as exc:                        # noqa: BLE001
            stats['missing_decks'].append('%s（查询失败 %s）' % (deck, exc))
            continue
        per_deck.append((deck, cids))
        stats['total'] += len(cids)

    todo = []
    for deck, cids in per_deck:
        rows = _read_bulk(col, cids, field)
        changed = 0
        for cid, due, word, pos in rows:
            if due == pos:
                continue
            changed += 1
            todo.append((cid, pos))
            stats['old'].append((cid, due))
            if len(stats['samples']) < 5:
                stats['samples'].append((word, due, pos))
        stats['by_deck'][deck] = (len(rows), changed)

    if todo:
        if not _write_bulk(col, todo):
            stats['failed'] = len(todo)
        else:
            stats['changed'] = len(todo)
    return stats


# ------------------------------------------------------------ 慢路径：旧版逐张

def _write_card(col, card, pos):
    card.due = pos
    try:
        col.update_card(card)
        return True
    except Exception:                                   # noqa: BLE001
        pass
    try:
        col.db.execute('update cards set due=? where id=?', pos, card.id)
        col.db.commit()
        return True
    except Exception:                                   # noqa: BLE001
        return False


def reorder_slow(col, cfg):
    field = cfg['field']
    stats = {'total': 0, 'changed': 0, 'missing_decks': [], 'failed': 0,
             'verify_bad': 0, 'samples': [], 'by_deck': {}, 'old': []}
    touched = []
    for deck in cfg['decks']:
        try:
            d = col.decks.by_name(deck)
        except Exception:                               # noqa: BLE001
            d = None
        if not d:
            stats['missing_decks'].append(deck)
            continue
        try:
            cids = col.find_cards('did:%d is:new' % d['id'])
        except Exception as exc:                        # noqa: BLE001
            stats['missing_decks'].append('%s（查询失败 %s）' % (deck, exc))
            continue
        changed = 0
        for cid in cids:
            card = col.get_card(cid)
            note = card.note()
            pos = _position(note, field)
            stats['total'] += 1
            if card.due == pos:
                continue
            old_due = card.due
            if len(stats['samples']) < 5:
                stats['samples'].append((_word_of(note), old_due, pos))
            if _write_card(col, card, pos):
                stats['changed'] += 1
                changed += 1
                touched.append((cid, pos))
                stats['old'].append((cid, old_due))
            else:
                stats['failed'] += 1
        stats['by_deck'][deck] = (len(cids), changed)
    for cid, pos in touched[:200]:
        try:
            if col.get_card(cid).due != pos:
                stats['verify_bad'] += 1
        except Exception:                               # noqa: BLE001
            stats['verify_bad'] += 1
    return stats


# ---------------------------------------------------------------------------

def _word_of(note):
    for wf in WORD_FIELDS:
        try:
            v = note[wf]
        except Exception:                               # noqa: BLE001
            continue
        if v:
            return v
    try:
        return note.fields[0] if note.fields else ''
    except Exception:                                   # noqa: BLE001
        return ''


def _backup_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), BACKUP_NAME)


def _save_backup(old):
    """重排前把旧位置存一份，供「撤销上次重排」用。"""
    if not old:
        return False
    try:
        data = {'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                'due': dict((str(cid), int(due)) for cid, due in old)}
        tmp = _backup_path() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, _backup_path())
        return True
    except Exception as exc:                            # noqa: BLE001
        print('[jiten_reorder] 备份旧位置失败：%s: %s' % (type(exc).__name__, exc))
        return False


def _load_backup():
    p = _backup_path()
    if not os.path.exists(p):
        return None
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def undo(verbose=True):
    """把「上次重排」改过的位置写回去，然后删掉备份（一次性）。"""
    col = mw.col
    if col is None:
        return None
    try:
        data = _load_backup()
    except Exception as exc:                            # noqa: BLE001
        if verbose:
            showInfo('读取备份失败：%s: %s' % (type(exc).__name__, exc), title=MENU_UNDO)
        return None
    if not data or not data.get('due'):
        if verbose:
            showInfo('没有可撤销的重排记录。', title=MENU_UNDO)
        return None
    pairs = [(int(k), int(v)) for k, v in data['due'].items()]
    failed = 0
    if not _write_bulk(col, pairs):
        for cid, pos in pairs:
            try:
                card = col.get_card(cid)
            except Exception:                           # noqa: BLE001
                failed += 1
                continue
            if not _write_card(col, card, pos):
                failed += 1
    try:
        mw.reset()
    except Exception:                                   # noqa: BLE001
        pass
    try:
        os.remove(_backup_path())
    except Exception:                                   # noqa: BLE001
        pass
    msg = '已把 %d 张卡的位置恢复到 %s 的状态（失败 %d）。' % (
        len(pairs) - failed, data.get('ts', '上次重排前'), failed)
    if verbose:
        showInfo(msg, title=MENU_UNDO)
    else:
        print('[jiten_reorder] ' + msg)
    return {'restored': len(pairs) - failed, 'failed': failed}


# ---------------------------------------------------------------------------

def reorder(verbose=False):
    col = mw.col
    if col is None:
        return None
    cfg = _cfg()
    try:
        stats = reorder_fast(col, cfg)
        if stats['failed']:
            # 批量写失败：退回逐张 ORM（通常只是 executemany 不可用）
            stats = reorder_slow(col, cfg)
    except Exception as exc:                            # noqa: BLE001
        print('[jiten_reorder] 批量路径不可用，退回逐张：%s: %s'
              % (type(exc).__name__, exc))
        stats = reorder_slow(col, cfg)

    if stats['changed']:
        _save_backup(stats.get('old') or [])
        try:
            mw.reset()
        except Exception:                               # noqa: BLE001
            pass

    if verbose:
        msg = ('新卡 %d 张：改了 %d 张位置（失败 %d，回读不符 %d）\n'
               % (stats['total'], stats['changed'], stats['failed'],
                  stats['verify_bad']))
        if stats['by_deck']:
            msg += '\n分牌组（新卡 / 改了）：\n'
            for deck, (n, c) in stats['by_deck'].items():
                msg += '  %s  %d / %d\n' % (deck.split('::')[-1], n, c)
        if stats['samples']:
            msg += '\n前几例（词 / 原位置 → 新位置）：\n'
            for w, old, new in stats['samples']:
                msg += '  %s  %s → %s\n' % (w or '(无名)', old, new)
        if stats['missing_decks']:
            msg += '\n找不到/查不了：%s\n' % '、'.join(stats['missing_decks'])
        showInfo(msg, title=MENU_LABEL)
    else:
        print('[jiten_reorder] 新卡 %d 张，改了 %d 张位置' % (stats['total'],
                                                       stats['changed']))
    return stats


def _auto():
    try:
        if _cfg()['autoRun']:
            reorder(verbose=False)
    except Exception as exc:                            # noqa: BLE001
        print('[jiten_reorder] 自动重排失败：%s: %s' % (type(exc).__name__, exc))


def _menu():
    a = QAction(MENU_LABEL, mw)
    a.triggered.connect(lambda: reorder(verbose=True))
    mw.form.menuTools.addAction(a)
    b = QAction(MENU_UNDO, mw)
    b.triggered.connect(lambda: undo(verbose=True))
    mw.form.menuTools.addAction(b)


_menu()
gui_hooks.profile_did_open.append(_auto)
