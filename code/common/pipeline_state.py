# -*- coding: utf-8 -*-
r"""每集流水线账本（`data/pipeline/state/<slug>.json`）—— 阶段进度与产物哈希。

解决什么问题
------------
阶段 0–5 是「六个能独立跑的命令」，共享 `data/pipeline/gen/`、`data/vocab/` 这类固定
目录。换集后上一集的产出还躺在原地、同批号会顶替真产出；哪些批次通过了 `verify`、
`mine_candidates.json` 有没有被重跑覆盖，只能靠人眼和 mtime 猜。

本模块把「这一集跑到哪一步、每一步的产物是什么」写成一份**附加的**账本：

    {
      "schema": 1,
      "tag": "动画::<作品>::<季>::第01集",
      "stage": "mine_write",
      "status": "done",
      "created_at": "...", "updated_at": "...",
      "stages": {
        "stage2_write": {"status": "done", "at": "...", "note": "..."},
        ...
      },
      "artifacts": {
        "stage2_write": [
          {"path": "data/pipeline/gen/manifest.json", "kind": "file",
           "sha256": "...", "bytes": 1234},
          {"path": "data/pipeline/gen", "kind": "dir",
           "count": 14, "bytes": 45678, "sha256": "..."}
        ]
      }
    }

**账本只是附加事实来源**：不存在时一切照旧，所有脚本仍可单独跑。`gate` 用来在
阶段 N+1 前检查阶段 N 的产物是否还在、有没有被改过；`status` 打印「这集到哪一步了」。

刻意不做的事
------------
* **不移动/隔离中间产物**：那要改 `pipeline.py` / `mine.py` 的落盘路径与所有下游，
  风险远大于收益；账本先把「进度与哈希」做成确定判断。
* **不替用户判断该不该重跑**：`gate` 只报问题，不自动删除或重建。
* **不写 Anki**：只读文件系统。

用法::

    python code/cli.py state status
    python code/cli.py state status --tag "动画::<作品>::<季>::第01集" --json
    python code/cli.py state record --tag "…" --stage stage2_write --artifact data/pipeline/gen
    python code/cli.py state gate --tag "…" --stage stage2_write
    python code/cli.py pipeline status            # 同一个入口的别名
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import paths as WSP  # noqa: E402
import textio  # noqa: E402

SCHEMA = 1
DEFAULT_DIR = os.path.join(WSP.DATA_PIPELINE, 'state')
SKIP_DIRS = {'__pycache__', '.git', 'node_modules', 'pylibs'}
SKIP_SUFFIX = ('.tmp', '.pyc', '.pyo')


def state_dir():
    return os.environ.get('PIPELINE_STATE_DIR') or DEFAULT_DIR


def _now():
    return dt.datetime.now().isoformat(timespec='seconds')


def slug(tag):
    """集标签 → 安全文件名（保留中日文与数字；`::` 变 `__`）。"""
    text = (tag or '').strip() or 'unknown'
    text = text.replace('::', '__')
    out = []
    for ch in text:
        if ch.isalnum() or ch in ('-', '_', '.') or '\u3040' <= ch <= '\u30ff' \
                or '\u4e00' <= ch <= '\u9fff':
            out.append(ch)
        elif ch in ('/', '\\', ' ', '\t', ':', '|'):
            out.append('_')
    safe = ''.join(out).strip('._') or 'unknown'
    return safe[:96]


def state_path(tag):
    return os.path.join(state_dir(), slug(tag) + '.json')


def _rel(path):
    try:
        rel = os.path.relpath(path, WSP.ROOT)
    except ValueError:
        return os.path.abspath(path)
    return rel.replace('\\', '/')


def _sha_file(path):
    h = hashlib.sha256()
    size = 0
    with open(path, 'rb') as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def artifact(path):
    """一个文件/目录的指纹：文件记 sha256+字节；目录记聚合 sha256+件数+字节。"""
    full = path if os.path.isabs(path) else os.path.join(WSP.ROOT, path)
    rec = {'path': _rel(full), 'kind': 'missing'}
    if not os.path.exists(full):
        return rec
    if os.path.isfile(full):
        try:
            digest, size = _sha_file(full)
        except OSError as exc:
            return {'path': _rel(full), 'kind': 'error', 'error': str(exc)}
        rec.update({'kind': 'file', 'sha256': digest, 'bytes': size})
        return rec
    # 目录：按相对路径排序后聚合（只看文件内容，不看 mtime）
    rows = []
    total = 0
    for dirpath, dirnames, filenames in os.walk(full):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in sorted(filenames):
            if fn.endswith(SKIP_SUFFIX):
                continue
            p = os.path.join(dirpath, fn)
            try:
                digest, size = _sha_file(p)
            except OSError:
                continue
            rows.append('%s\t%d\t%s' % (_rel(p), size, digest))
            total += size
    h = hashlib.sha256('\n'.join(sorted(rows)).encode('utf-8')).hexdigest()
    rec.update({'kind': 'dir', 'sha256': h, 'count': len(rows), 'bytes': total})
    return rec


def _empty(tag):
    now = _now()
    return {'schema': SCHEMA, 'tag': tag, 'stage': '', 'status': '',
            'created_at': now, 'updated_at': now,
            'stages': {}, 'artifacts': {}, 'notes': []}


def load(tag):
    path = state_path(tag)
    if not os.path.exists(path):
        return _empty(tag)
    try:
        data = textio.load_json(path)
    except Exception:                                      # noqa: BLE001
        return _empty(tag)
    if not isinstance(data, dict):
        return _empty(tag)
    data.setdefault('schema', SCHEMA)
    data.setdefault('tag', tag)
    data.setdefault('stages', {})
    data.setdefault('artifacts', {})
    data.setdefault('notes', [])
    return data


def save(data):
    path = state_path(data['tag'])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    textio.write_text(tmp, json.dumps(data, ensure_ascii=False, indent=1) + '\n')
    os.replace(tmp, path)
    return path


def record(tag, stage, status='done', artifacts=None, note=''):
    """记录一个阶段完成；`artifacts` 是文件/目录路径列表（可省略）。"""
    data = load(tag)
    now = _now()
    data['stages'][stage] = {'status': status, 'at': now,
                             **({'note': note} if note else {})}
    recs = [artifact(p) for p in (artifacts or [])]
    if recs:
        data['artifacts'][stage] = recs
    data['stage'] = stage
    data['status'] = status
    data['updated_at'] = now
    if note:
        data['notes'].append({'at': now, 'stage': stage, 'note': note})
        data['notes'] = data['notes'][-50:]
    path = save(data)
    return path, data


def list_states():
    d = state_dir()
    if not os.path.isdir(d):
        return []
    out = []
    for name in sorted(os.listdir(d)):
        if not name.endswith('.json'):
            continue
        try:
            data = textio.load_json(os.path.join(d, name))
        except Exception:                                  # noqa: BLE001
            continue
        if isinstance(data, dict) and data.get('tag'):
            out.append(data)
    out.sort(key=lambda x: x.get('updated_at') or '', reverse=True)
    return out


def gate(tag, stage):
    """检查某阶段的产物是否齐全且哈希未变；返回 (ok, problems)。"""
    data = load(tag)
    problems = []
    if stage not in (data.get('stages') or {}):
        return False, ['账本里没有阶段 %s（先跑该阶段并 record）' % stage]
    recs = (data.get('artifacts') or {}).get(stage) or []
    if not recs:
        return True, []          # 只记了状态、没有产物（rank/ruby/retag 这类）
    for rec in recs:
        full = os.path.join(WSP.ROOT, rec['path'])
        now = artifact(full)
        if now.get('kind') == 'missing':
            problems.append('产物不见了：%s' % rec['path'])
            continue
        if now.get('kind') == 'error':
            problems.append('读不了：%s（%s）' % (rec['path'], now.get('error')))
            continue
        if now.get('sha256') != rec.get('sha256'):
            problems.append('产物已变化：%s' % rec['path'])
    return not problems, problems


# ============================================================================
# CLI
# ============================================================================
def _print_one(data, as_json=False):
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
        return
    print('集标签    %s' % data.get('tag'))
    print('最后阶段  %s（%s）' % (data.get('stage') or '—', data.get('status') or '—'))
    print('更新时间  %s' % (data.get('updated_at') or '—'))
    stages = data.get('stages') or {}
    if not stages:
        print('  （还没有记录任何阶段）')
        return
    print('阶段：')
    for name in sorted(stages):
        info = stages[name]
        arts = (data.get('artifacts') or {}).get(name) or []
        extra = ''
        if arts:
            extra = '  ' + '、'.join(
                '%s(%s)' % (r['path'], r.get('count') if r.get('kind') == 'dir'
                            else r.get('bytes')) for r in arts)
        print('  %-16s %-10s %s%s' % (name, info.get('status'), info.get('at'), extra))


def main(argv=None):
    ap = argparse.ArgumentParser(description='每集流水线账本（附加事实来源，不写 Anki）')
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('status', help='看一集或全部集的阶段进度')
    p.add_argument('--tag', help='集标签；省略则列出全部')
    p.add_argument('--json', action='store_true')

    p = sub.add_parser('record', help='记录一个阶段完成（可选附带产物哈希）')
    p.add_argument('--tag', required=True)
    p.add_argument('--stage', required=True)
    p.add_argument('--status', default='done',
                   choices=('done', 'dry', 'skipped', 'needs_llm', 'failed'))
    p.add_argument('--artifact', action='append', default=[],
                   help='产物路径（可重复；文件或目录）')
    p.add_argument('--note', default='')
    p.add_argument('--json', action='store_true')

    p = sub.add_parser('gate', help='检查某阶段产物是否齐全、哈希是否未变')
    p.add_argument('--tag', required=True)
    p.add_argument('--stage', required=True)
    p.add_argument('--json', action='store_true')

    a = ap.parse_args(argv)
    if a.cmd == 'status':
        if a.tag:
            _print_one(load(a.tag), a.json)
        else:
            rows = list_states()
            if a.json:
                print(json.dumps(rows, ensure_ascii=False, indent=1))
            elif not rows:
                print('还没有任何账本（%s）' % _rel(state_dir()))
            else:
                print('%-52s %-16s %-10s %s' % ('集标签', '最后阶段', '状态', '更新'))
                for d in rows:
                    print('%-52s %-16s %-10s %s'
                          % (d.get('tag'), d.get('stage') or '—',
                             d.get('status') or '—', d.get('updated_at') or '—'))
        return 0

    if a.cmd == 'record':
        path, data = record(a.tag, a.stage, status=a.status,
                            artifacts=a.artifact, note=a.note)
        if a.json:
            print(json.dumps({'path': _rel(path), 'state': data},
                             ensure_ascii=False, indent=1))
        else:
            print('已记录 %s ｜ %s → %s' % (a.tag, a.stage, _rel(path)))
            for rec in (data.get('artifacts') or {}).get(a.stage, []):
                if rec.get('kind') == 'dir':
                    print('  %s  目录 %d 个文件 / %d bytes  %s'
                          % (rec['path'], rec.get('count', 0), rec.get('bytes', 0),
                             (rec.get('sha256') or '')[:12]))
                elif rec.get('kind') == 'file':
                    print('  %s  文件 %d bytes  %s'
                          % (rec['path'], rec.get('bytes', 0),
                             (rec.get('sha256') or '')[:12]))
                else:
                    print('  %s  ⚠ %s' % (rec.get('path'), rec.get('kind')))
        return 0

    if a.cmd == 'gate':
        ok, problems = gate(a.tag, a.stage)
        if a.json:
            print(json.dumps({'ok': ok, 'problems': problems},
                             ensure_ascii=False, indent=1))
        else:
            if ok:
                print('✓ %s 的 %s 产物齐全、哈希未变。' % (a.tag, a.stage))
            else:
                print('✗ %s 的 %s 有 %d 个问题：' % (a.tag, a.stage, len(problems)))
                for p in problems:
                    print('  - %s' % p)
        return 0 if ok else 1
    return 2


if __name__ == '__main__':
    sys.exit(main())
