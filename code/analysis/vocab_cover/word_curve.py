# -*- coding: utf-8 -*-
"""词汇量 → 作品覆盖率曲线：还要学多少词，才能把「看得懂」推到 90% / 95%。

回答三个问题
------------
1. **现在什么水平**：逐部作品算出词元级覆盖率（口径与 ``vocab cover`` 一致）。
2. **还要学多少词**：把所有生词按语料频次排序，逐个当作已学，求平均覆盖率达到
   88/90/92/95/97% 时累计学了多少词。给两条顺序：
   - 「频次顺序」= 挑当前作品里最常出现的生词学（≈ 你按番抽词的流程）
   - 「core6000 顺序」= 先把 core6000 剩下的一路刷完（对看番覆盖率很不划算）
3. **每集预学几个词值不值**：取每部作品第 1 集，把最高频的 K 个生词当已学，
   看覆盖率涨多少点。

口径
----
- 分母 = 全部词元（含语法词）；语法词一律算懂（``Token.understood_lenient``）。
- 专有名词 / 感动词 / 数词：既不进「已学」，也不进「待学池」——它们是剧里自然
  习得的东西，不该算进词汇量债务。
- 生词身份用 ``Token.key``（已吃过「同词异表记」那次修复，见
  ``jp_tok.Vocabulary.match`` 的注释）。

用法::

    python code/analysis/vocab_cover/word_curve.py           # 全量（31 部，约 5 分钟）
    python code/analysis/vocab_cover/word_curve.py --works 5 # 只跑前 5 部，冒烟用

产物（默认 ``output/reports/vocab_cover/``）::

    vocab-coverage-<日期>.md     人读报告
    vocab-coverage-<日期>-works.tsv      逐部现状 + 到 90/95% 的价目
    vocab-coverage-<日期>-curve.tsv      词汇量 -> 平均覆盖率
    vocab-coverage-<日期>-marginal.tsv   每集预学 20/40 词的收益
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

from _deps import STATE_JSON, add_pylibs  # noqa: E402
import textio  # noqa: E402

add_pylibs()

import analyze  # noqa: E402
import jp_tok  # noqa: E402
import srt as srt_mod  # noqa: E402

# code/analysis/vocab_cover -> 工作区根
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
SUBTITLES = os.path.join(_ROOT, 'subtitles')
OUT_DEFAULT = os.path.join(_ROOT, 'output', 'reports', 'vocab_cover')
EXTS = ('.ass', '.srt', '.ssa', '.vtt')
# 分母：词汇词 + 语法词（语法词算懂）
DEN = set(jp_tok.VOCAB_BUCKETS) | {'grammar'}
# 不计入「待学池」的档位：剧里自然习得，不是词汇量债务
NOT_DEBT = {'proper', 'interj', 'numeral'}
TARGETS = (88, 90, 92, 95, 97)


def build_argparser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description='词汇量 -> 作品覆盖率曲线',
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__)
    ap.add_argument('--sub', default=SUBTITLES, help='字幕根目录（每部一个子目录）')
    ap.add_argument('--out', default=OUT_DEFAULT, help='产物目录')
    ap.add_argument('--state', default=STATE_JSON, help='换一份词汇快照 JSON')
    ap.add_argument('--works', type=int, default=0, help='只跑前 N 部（冒烟用，0=全部）')
    ap.add_argument('--marginal-episodes', type=int, default=0,
                    help='算「每集预学」收益时取几部作品（默认 0=全部，避免只挑简单的）')
    ap.add_argument('--quiet', action='store_true', help='不打印进度')
    return ap


# ------------------------------------------------------------------ 采集
def vocab_of(path: str, vocab) -> list:
    """一集字幕 -> 参与统计的词元列表。"""
    _sents, clean, _ep = analyze.sentences_of(srt_mod.read_text(path), is_srt=True)
    vocab._tok_cache = {}
    return [t for t in vocab.tokenize(clean) if t.bucket in DEN]


def word_id(t) -> str:
    return t.key or jp_tok.norm_word(t.surface) or t.surface


def collect_works(vocab, root: str, limit: int = 0, quiet: bool = False) -> dict:
    """-> {作品: {eps, total, known, unk: Counter}}"""
    names = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
    if limit:
        names = names[:limit]
    works = {}
    for name in names:
        wdir = os.path.join(root, name)
        eps = sorted(f for f in os.listdir(wdir) if f.lower().endswith(EXTS))
        if not eps:
            continue
        total = known = 0
        unk = collections.Counter()
        for f in eps:
            try:
                toks = vocab_of(os.path.join(wdir, f), vocab)
            except Exception:
                continue
            for t in toks:
                total += 1
                if t.understood_lenient:
                    known += 1
                elif t.bucket not in NOT_DEBT:
                    unk[word_id(t)] += 1
        if total:
            works[name] = {'eps': len(eps), 'total': total, 'known': known, 'unk': unk}
            if not quiet:
                print('  [采] %-45s %5d 词元  %.1f%%'
                      % (name, total, 100.0 * known / total))
    return works


def pct(works, name) -> float:
    w = works[name]
    return 100.0 * w['known'] / w['total']


def avg_pct(works) -> float:
    if not works:
        return 0.0
    return sum(pct(works, n) for n in works) / len(works)


# ------------------------------------------------------------------ 曲线
def order_frequency(works) -> list:
    pooled = collections.Counter()
    for w in works.values():
        pooled.update(w['unk'])
    return [w for w, _n in pooled.most_common()]


def order_core6000(works, vocab) -> list:
    """先学 core6000 剩下的（按排名），再学其余（按语料频次）。"""
    def key(w):
        e = vocab.words.get(w)
        if e is None:
            return (2, 0)
        return (0, e['core']) if e.get('core') else (1, 0)
    return sorted(order_frequency(works), key=key)


def curve(works, order) -> list:
    """-> [(累计学了几个词, 31 部平均覆盖率)]"""
    known = {n: works[n]['known'] for n in works}
    out = []
    for i, w in enumerate(order, 1):
        for n in works:
            c = works[n]['unk'].get(w)
            if c:
                known[n] += c
        out.append((i, sum(100.0 * known[n] / works[n]['total'] for n in works)
                    / len(works)))
    return out


def first_hit(curve_rows, target):
    for v, avg in curve_rows:
        if avg >= target:
            return v
    return None


def per_work_targets(works, order) -> dict:
    """-> {作品: (V90, V95)}，按频次顺序。"""
    known = {n: works[n]['known'] for n in works}
    got = {}
    for i, w in enumerate(order, 1):
        for n in works:
            c = works[n]['unk'].get(w)
            if c:
                known[n] += c
        for n in works:
            cov = 100.0 * known[n] / works[n]['total']
            slot = got.setdefault(n, {})
            if 'v90' not in slot and cov >= 90:
                slot['v90'] = i
            if 'v95' not in slot and cov >= 95:
                slot['v95'] = i
    return got


# ------------------------------------------------------------------ 预学收益
def marginal(works, vocab, root: str, picks: int = 0) -> list:
    """每部作品第 1 集：预学最高频 K 个词后覆盖率涨多少点。

    ``picks=0`` 表示全部作品（默认）——只挑好作品会把这个收益算得虚高。
    """
    rows = []
    picked = sorted(works, key=lambda n: -pct(works, n))
    if picks:
        picked = picked[:picks]
    for name in picked:
        wdir = os.path.join(root, name)
        eps = sorted(f for f in os.listdir(wdir) if f.lower().endswith(EXTS))
        if not eps:
            continue
        try:
            toks = vocab_of(os.path.join(wdir, eps[0]), vocab)
        except Exception:
            continue
        n = len(toks)
        if not n:
            continue
        base = sum(1 for t in toks if t.understood_lenient)
        unk = collections.Counter(word_id(t) for t in toks
                                  if not t.understood_lenient
                                  and t.bucket not in NOT_DEBT)
        add20 = sum(c for _w, c in unk.most_common(20))
        add40 = sum(c for _w, c in unk.most_common(40))
        rows.append({'work': name,
                     'ep1': 100.0 * base / n,
                     'top20': 100.0 * (base + add20) / n,
                     'top40': 100.0 * (base + add40) / n,
                     'words': [w for w, _c in unk.most_common(20)]})
    return rows


# ------------------------------------------------------------------ 产物
def write_outputs(outdir, date, works, vocab, curve_freq, curve_core,
                  work_targets, marg, current_vocab) -> list:
    os.makedirs(outdir, exist_ok=True)
    base = 'vocab-coverage-%s' % date
    made = []

    rows = ['work\teps\ttokens\tbase_pct\tV90\tV95']
    for n in sorted(works, key=lambda x: -pct(works, x)):
        t = work_targets.get(n, {})
        rows.append('%s\t%d\t%d\t%.2f\t%s\t%s'
                    % (n, works[n]['eps'], works[n]['total'], pct(works, n),
                       t.get('v90', ''), t.get('v95', '')))
    p = os.path.join(outdir, base + '-works.tsv')
    textio.write_text(p, '\n'.join(rows) + '\n')
    made.append(p)

    rows = ['V\tfrequency_order\tcore6000_order']
    d1, d2 = dict(curve_freq), dict(curve_core)
    for v in sorted(set(list(d1) + list(d2))):
        if v % 100 == 0 or v in (1, 20, 50):
            rows.append('%d\t%.2f\t%.2f' % (v, d1.get(v, -1), d2.get(v, -1)))
    p = os.path.join(outdir, base + '-curve.tsv')
    textio.write_text(p, '\n'.join(rows) + '\n')
    made.append(p)

    rows = ['work\tep1_pct\ttop20_pct\ttop40_pct\ttop20_words']
    for r in marg:
        rows.append('%s\t%.2f\t%.2f\t%.2f\t%s'
                    % (r['work'], r['ep1'], r['top20'], r['top40'], ' '.join(r['words'])))
    p = os.path.join(outdir, base + '-marginal.tsv')
    textio.write_text(p, '\n'.join(rows) + '\n')
    made.append(p)

    L = []
    A = L.append
    A('# 词汇量 → 作品覆盖率（%s）' % date)
    A('')
    A('> 语料：`subtitles/` 下 %d 部作品 ｜ 口径：`vocab cover` 宽口径「我实际能懂」'
      % len(works))
    A('> 分母含语法词（语法词算懂）；专有名词/感动词/数词不进词汇量债务')
    A('')
    A('## 当前水平')
    A('')
    A('| 指标 | 数值 |')
    A('|---|---|')
    A('| 已学去重词汇 | %d |' % current_vocab)
    A('| 平均覆盖率 | **%.2f%%** |' % avg_pct(works))
    A('| 区间 | %.1f – %.1f%% |' % (min(pct(works, n) for n in works),
                                    max(pct(works, n) for n in works)))
    A('')
    A('## 要到多少词')
    A('')
    A('| 目标 | 频次顺序 | core6000 顺序 | 后者累计词汇 |')
    A('|---|---|---|---|')
    for t in TARGETS:
        vf, vc = first_hit(curve_freq, t), first_hit(curve_core, t)
        A('| %d%% | %s | %s | %s |'
          % (t, '+%d' % vf if vf else '—', '+%d' % vc if vc else '—',
             current_vocab + vc if vc else '—'))
    A('')
    A('「频次顺序」= 挑当前作品里最常出现的生词学（≈ 按番抽词）；')
    A('「core6000 顺序」= 先把 core6000 剩下的一路刷完 —— 对看番覆盖率很不划算。')
    A('')
    A('## 每部作品')
    A('')
    A('| 作品 | 当前 | 到 90% | 到 95% |')
    A('|---|---|---|---|')
    for n in sorted(works, key=lambda x: -pct(works, x)):
        t = work_targets.get(n, {})
        v90 = '已达标' if pct(works, n) >= 90 else ('+%d' % t['v90'] if 'v90' in t else '—')
        v95 = '+%d' % t['v95'] if 'v95' in t else '—'
        A('| %s | %.1f%% | %s | %s |' % (n, pct(works, n), v90, v95))
    A('')
    if marg:
        gains = [r['top20'] - r['ep1'] for r in marg]
        A('## 每集预学 20 个最高频生词')
        A('')
        A('| 作品 | 第1集 | 预学20词 | 预学40词 |')
        A('|---|---|---|---|')
        for r in sorted(marg, key=lambda x: -x['top20']):
            A('| %s | %.1f%% | **%.1f%%** | %.1f%% |'
              % (r['work'], r['ep1'], r['top20'], r['top40']))
        A('')
        A('平均 **+%.1f 点**（范围 +%.1f ~ +%.1f）。'
          % (sum(gains) / len(gains), min(gains), max(gains)))
        A('')
    A('## 口径提醒')
    A('')
    A('- 覆盖率 ≠ 理解度：85% 是每 7 个词漏 1 个，字幕看番够用；95% 才是「读得舒服」的起点。')
    A('- 这是**字幕口语语料**，小说/新闻会更难 2–4 个点。')
    A('- 重新跑一遍：`python code/analysis/vocab_cover/word_curve.py`')
    p = os.path.join(outdir, base + '.md')
    textio.write_text(p, '\n'.join(L) + '\n')
    made.append(p)
    return made


def main(argv=None) -> int:
    args = build_argparser().parse_args(argv)
    textio.setup()
    vocab = jp_tok.Vocabulary.load(args.state, split_mode='A')
    works = collect_works(vocab, args.sub, args.works, args.quiet)
    if not works:
        print('没有可用的字幕。检查 --sub：%s' % args.sub, file=sys.stderr)
        return 2

    order_f = order_frequency(works)
    order_c = order_core6000(works, vocab)
    c_f, c_c = curve(works, order_f), curve(works, order_c)
    targets = per_work_targets(works, order_f)
    marg = marginal(works, vocab, args.sub, args.marginal_episodes)

    current = sum(1 for e in vocab.words.values() if e.get('known'))
    made = write_outputs(args.out, dt.date.today().isoformat(), works, vocab,
                         c_f, c_c, targets, marg, current)

    print('')
    if not args.quiet:
        print('平均覆盖率 %.2f%%（%d 部）' % (avg_pct(works), len(works)))
        for t in TARGETS:
            vf, vc = first_hit(c_f, t), first_hit(c_c, t)
            print('  到 %d%%：频次顺序 +%s 词 ／ core6000 顺序 +%s 词'
                  % (t, vf if vf else '—', vc if vc else '—'))
    for p in made:
        print('  → %s' % os.path.relpath(p))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
