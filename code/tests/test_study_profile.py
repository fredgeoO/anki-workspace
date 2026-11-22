# -*- coding: utf-8 -*-
"""回归：学习分析（study_profile.py）的去重、窗口、成熟度与报告。

纯离线：临时 SQLite 建最小 Anki schema，不碰 live 收藏、不连 AnkiConnect。
跑法：& $PY code\\tests\\test_study_profile.py
"""
import datetime
import os
import sqlite3
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_CODE = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_CODE, 'common'))
sys.path.insert(0, os.path.join(_CODE, 'analysis'))

import anki_api as AK          # noqa: E402
import paths as WSP            # noqa: E402
import textio                  # noqa: E402  UTF-8 stdio 唯一入口
import study_profile as SP     # noqa: E402

FAIL = []
SEP = '\x1f'
TZ = datetime.timezone(datetime.timedelta(hours=8))
NOW = datetime.datetime(2026, 11, 22, 19, 0, tzinfo=TZ)
CRT = int(datetime.datetime(2026, 6, 9, 4, 0, tzinfo=TZ).timestamp())


def check(name, cond, detail=''):
    print('%s %s%s' % ('  [OK]  ' if cond else '  [FAIL]', name,
                       '' if cond else '  ← %s' % detail))
    if not cond:
        FAIL.append(name)


def ms(dt):
    return int(dt.timestamp() * 1000)


def fields_for(name):
    return {
        'Japanese Vocabulary': [
            'Index', 'JitenAnimeRank', 'JitenGlobalRank', 'Word', 'Sentence',
            'Sentence HTML', 'Sentence Translation', 'Transliteration', 'Meaning',
            'Part of Speech', 'AINote', 'Word Audio', 'Sentence Audio',
            'Pitch Accent URL', 'Pitch Accent',
        ],
        'eggrolls-JLPT10k-v3.5': [
            'NoteID', 'JitenAnimeRank', 'JitenGlobalRank', 'VocabKanji', 'VocabPitch',
            'VocabPoS', 'VocabFurigana', 'VocabDefSC', 'VocabDefTC', 'VocabPlus',
            'VocabAudio', 'SentType1', 'SentKanji1', 'SentFurigana1', 'SentDefSC1',
        ],
        'Basic': ['Sentence', 'Word', 'Sentence HTML', 'AINote', 'Image', 'Sentence Audio', 'Source', 'URL'],
        'Japanese Proper Noun': ['Index', 'Word', 'Reading', 'Meaning', 'Intro'],
        'どんなときどう使う日本語表現文型Note': ['Index', 'Card', 'MeaningCN'],
    }[name]


def flds(name, **values):
    return SEP.join(str(values.get(field, '')) for field in fields_for(name))


def build_db(path):
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.executescript('''
        CREATE TABLE col (id INTEGER PRIMARY KEY, crt INTEGER, conf TEXT);
        CREATE TABLE config (key TEXT PRIMARY KEY, val TEXT);
        CREATE TABLE decks (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE notetypes (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE fields (ntid INTEGER, ord INTEGER, name TEXT);
        CREATE TABLE notes (id INTEGER PRIMARY KEY, mid INTEGER, tags TEXT, flds TEXT);
        CREATE TABLE cards (id INTEGER PRIMARY KEY, nid INTEGER, did INTEGER,
                            type INTEGER, queue INTEGER, ivl INTEGER, factor INTEGER,
                            reps INTEGER, lapses INTEGER, due INTEGER);
        CREATE TABLE revlog (id INTEGER PRIMARY KEY, cid INTEGER, ease INTEGER,
                             ivl INTEGER, lastIvl INTEGER, factor INTEGER,
                             time INTEGER, type INTEGER);
    ''')
    con.execute('INSERT INTO col (id, crt, conf) VALUES (1, ?, ?)', (CRT, ''))
    con.execute("INSERT INTO config (key, val) VALUES ('creationOffset', '-480')")
    con.execute("INSERT INTO config (key, val) VALUES ('rollover', '4')")
    for did, name in ((1, '0-日本语学习::0-词汇::0-素材生词'),
                      (2, '0-日本语学习::1-语法'),
                      (3, '0-日本语学习::0-词汇::3-专有词汇'),
                      (4, '0-日本语学习::2-例句')):
        con.execute('INSERT INTO decks (id, name) VALUES (?, ?)', (did, name))

    models = {
        'Japanese Vocabulary': 1,
        'eggrolls-JLPT10k-v3.5': 2,
        'Basic': 3,
        'Japanese Proper Noun': 4,
        'どんなときどう使う日本語表現文型Note': 5,
    }
    for name, mid in models.items():
        con.execute('INSERT INTO notetypes (id, name) VALUES (?, ?)', (mid, name))
        for ord_, field in enumerate(fields_for(name)):
            con.execute('INSERT INTO fields (ntid, ord, name) VALUES (?, ?, ?)', (mid, ord_, field))

    notes = [
        # nid, mid, tags, flds
        (1, 1, 'leech jp-core::1k',
         flds('Japanese Vocabulary', Word='猫', Transliteration='ねこ', Meaning='cat',
              Sentence='猫がいる', JitenAnimeRank='1000', **{'Word Audio': 'neko.mp3', 'AINote': '猫的讲解'})),
        (2, 1, '', flds('Japanese Vocabulary', Word='猫', Transliteration='ねこ',
                        Meaning='cat', Sentence='猫だ', JitenAnimeRank='1200')),
        (3, 1, 'jp-core::2k',
         flds('Japanese Vocabulary', Word='犬', Transliteration='いぬ', Meaning='dog',
              Sentence='犬がいる', JitenAnimeRank='4000', **{'Word Audio': 'inu.mp3', 'AINote': '狗的讲解'})),
        (4, 1, '',
         flds('Japanese Vocabulary', Word='鳥', Transliteration='とり', Meaning='bird',
              Sentence='鳥が飛ぶ', JitenAnimeRank='25000', **{'Word Audio': 'tori.mp3', 'AINote': '鸟的讲解'})),
        (5, 1, '',
         flds('Japanese Vocabulary', Word='空', Transliteration='そら', Meaning='sky',
              Sentence='空が青い', JitenAnimeRank='')),
        (6, 4, '', flds('Japanese Proper Noun', Word='東京', Reading='とうきょう', Meaning='Tokyo')),
        (7, 5, '日本語表現文型::N5',
         flds('どんなときどう使う日本語表現文型Note', Card='〜ている', MeaningCN='正在')),
        (8, 3, '', flds('Basic', Sentence='猫が好き', Word='猫')),
        (9, 2, 'eggrolls-JLPT10k-v3.5::2-N4',
         flds('eggrolls-JLPT10k-v3.5', VocabKanji='花', VocabFurigana='はな',
              VocabDefSC='flower', JitenAnimeRank='5000', SentKanji1='花が咲く',
              VocabAudio='hana.mp3')),
    ]
    for row in notes:
        con.execute('INSERT INTO notes (id, mid, tags, flds) VALUES (?, ?, ?, ?)', row)

    cards = [
        # id, nid, did, type, queue, ivl, factor, reps, lapses, due
        (1, 1, 1, 2, 2, 30, 2500, 1, 9, 0),
        (2, 2, 1, 0, 0, 0, 0, 0, 0, 0),
        (3, 3, 1, 2, 2, 5, 2500, 1, 0, 168),
        (4, 4, 1, 2, 2, 1, 2500, 1, 0, 167),
        (5, 5, 1, 0, 0, 0, 0, 0, 0, 0),
        (6, 6, 3, 0, 0, 0, 0, 0, 0, 0),
        (7, 7, 2, 2, 2, 10, 2500, 1, 0, 0),
        (8, 8, 4, 2, 2, 30, 2500, 1, 0, 0),
        (9, 9, 1, 0, 0, 0, 0, 0, 0, 0),
    ]
    for row in cards:
        con.execute('INSERT INTO cards (id, nid, did, type, queue, ivl, factor, reps, lapses, due) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', row)

    revlog = [
        # id, cid, ease, ivl, lastIvl, factor, time, type
        (ms(datetime.datetime(2026, 10, 1, 10, 0, tzinfo=TZ)), 4, 2, 1, 1, 2500, 10000, 1),
        (ms(datetime.datetime(2026, 11, 18, 10, 0, tzinfo=TZ)), 3, 1, 1, 1, 2500, 30000, 1),
        (ms(datetime.datetime(2026, 11, 20, 10, 0, tzinfo=TZ)), 1, 3, 30, 10, 2500, 20000, 2),
        (ms(datetime.datetime(2026, 11, 20, 11, 0, tzinfo=TZ)), 8, 3, 30, 10, 2500, 15000, 2),
        (ms(datetime.datetime(2026, 11, 21, 10, 0, tzinfo=TZ)), 7, 3, 10, 5, 2500, 12000, 2),
        (ms(datetime.datetime(2026, 11, 21, 11, 0, tzinfo=TZ)), 1, 1, 30, 30, 2500, 18000, 2),
    ]
    for row in revlog:
        con.execute('INSERT INTO revlog (id, cid, ease, ivl, lastIvl, factor, time, type) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?, ?)', row)
    con.commit()
    con.close()


def main():
    workdir = os.path.join(WSP.TEMP, 'test_study_profile')
    os.makedirs(workdir, exist_ok=True)
    db = os.path.join(workdir, 'collection.anki2')
    build_db(db)

    with AK.Snapshot.open(path=db) as snap:
        profile = SP.compute_profile(snap, now=NOW, target=None,
                                     source='snapshot', collection_path=db)

    vocab = profile['vocabulary']
    check('schema = 1', profile['schema'] == 1, profile['schema'])
    check('去重词形 5', vocab['all_words'] == 5, vocab['all_words'])
    check('已学词 3', vocab['studied_words'] == 3, vocab['studied_words'])
    check('未学词 2', vocab['unstudied_words'] == 2, vocab['unstudied_words'])
    check('成熟词 1', vocab['mature_words'] == 1, vocab['mature_words'])
    check('年轻词 2', vocab['young_words'] == 2, vocab['young_words'])
    check('词汇笔记 6（Basic/语法/专有名词不计）', vocab['notes_total'] == 6, vocab['notes_total'])
    check('已学笔记 3', vocab['notes_studied'] == 3, vocab['notes_studied'])
    check('重复词形 1（猫两张）', vocab['duplicate_words'] == 1, vocab['duplicate_words'])
    check('最多 2 张/词', vocab['max_notes_per_word'] == 2, vocab['max_notes_per_word'])
    check('专有名词单列 1', vocab['proper_nouns']['notes'] == 1, vocab['proper_nouns'])

    jlpt = {item['level']: item for item in vocab['by_jlpt']}
    check('JLPT N4 花 1 未学', jlpt['N4']['all'] == 1 and jlpt['N4']['studied'] == 0, jlpt)
    core = {item['band']: item for item in vocab['by_core_band']}
    check('jp-core 1k 猫', core['1k']['studied'] == 1, core)
    check('jp-core 2k 犬', core['2k']['studied'] == 1, core)

    windows = {item['id']: item for item in profile['speed']['windows']}
    check('近 7 天新增 2（猫/犬）', windows['7d']['new_words'] == 2, windows['7d'])
    check('近 7 天日均 2/7', abs(windows['7d']['per_day'] - round(2 / 7, 2)) < 1e-6, windows['7d'])
    check('近 1 天新增 0', windows['1d']['new_words'] == 0, windows['1d'])
    check('近 90 天新增 3', windows['90d']['new_words'] == 3, windows['90d'])
    check('一年窗口按 53 天有效', windows['365d']['covered_days'] == profile['data']['days_since_first_review'],
          windows['365d'])

    quality = profile['quality']
    check('缺 AINote 2（n2/n5）', quality['missing_ainote'] == 2, quality)
    check('缺音频 2（n2/n5）', quality['missing_audio'] == 2, quality)
    check('eggrolls 缺讲解不计', quality['by_model'][1]['missing_note'] == 0, quality['by_model'])

    grammar = profile['grammar']
    check('语法点 1/已学 1', grammar['points_total'] == 1 and grammar['points_studied'] == 1, grammar)
    check('例句卡 1/已学 1', profile['example_cards']['total'] == 1
          and profile['example_cards']['studied'] == 1, profile['example_cards'])

    load = profile['load']
    check('今日到期 3（词汇+语法+例句卡）', load['due_today'] == 3, load)
    check('未来合计 2', load['future_total'] == 2, load['future'])
    check('词汇新词积压 2', load['new_vocab_words'] == 2, load)
    check('词汇新卡 3', load['new_vocab_cards'] == 3, load)

    forecast = profile['forecast']
    check('下一里程碑 3000（已学 3）', forecast['next_milestone'] == 3000, forecast)
    check('还差 2997', forecast['remaining_to_milestone'] == 2997, forecast)
    check('积压按 2/30 天算 = 30 天', forecast['clear_backlog_days'] == 30, forecast)

    leech = [item for item in profile['weak']['leech_words'] if item['word'] == '猫']
    check('leech 猫 lapses=9', leech and leech[0]['lapses'] == 9, profile['weak']['leech_words'])

    markdown = SP.render_markdown(profile)
    check('报告标题带生成日期', '# 日语学习分析报告（2026-11-22）' in markdown, markdown[:80])
    check('报告含去重口径', '去重口径' in markdown, '')
    check('报告含给 AI 提示', '给 AI 的分析提示' in markdown, '')
    check('报告含窗口表', '最近 30 天' in markdown and '有效天数' in markdown, '')

    artifacts = SP.write_report(profile, out_dir=workdir)
    for key in ('json', 'md', 'latest_json', 'latest_md'):
        path = os.path.join(WSP.ROOT, artifacts[key].replace('/', os.sep))
        check('报告文件存在：%s' % key, os.path.exists(path), path)
    check('JSON 可解析', profile['artifacts']['json'].endswith('.json'), artifacts)

    print()
    if FAIL:
        print('✗ %d 项失败：%s' % (len(FAIL), FAIL))
        return 1
    print('✓ 全部通过')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
