# -*- coding: utf-8 -*-
r"""一键自检（selfcheck）—— 把散落的测试与自审收成一条命令。

为什么需要它
------------
`code/tests/` 有 36 个独立脚本、插件的 `test/` 有 4 个 `.mjs`，另外还有三件
「必须为 0」的自审（`anki_api.py audit`、`textio.py audit --strict`、
`cli.py list --check`）。以前只能人肉逐条跑、自己记哪条挂了；这里把
「跑什么、怎么判、失败去哪看」固定下来：

* **Python 测试**：一个文件一个子进程，互不污染；退出码非 0 即失败。
* **Node 测试**：同样一个文件一个进程。`--test-isolation=none` 会共享模块缓存，
  同一次进程里连续 import `client.js` 会命中旧模块，所以**绝不能**把 4 个文件
  塞进同一次 `node --test`——这里逐条跑。
* **语法警告门禁**：在进程内 `compile()` 全部活跃 `.py`，把 `SyntaxWarning`
  当错误（2026-12 的 `"\A" is an invalid escape sequence` 就是漏在这里）。
* **三件自审**：Anki 访问点、textio 编码、cli 入口存在性。

判定口径
--------
* 通过（PASS）：退出码 0。
* 跳过（SKIP）：测试因为**可选依赖**缺失而失败（`ModuleNotFoundError` /
  `ImportError`）。这是工作区既有约定：`sudachipy` / `requests` / `jmdictpy` /
  全局技能 local-llm 没装不算回归。SKIP 不影响总退出码，但会在小结里列出。
* 失败（FAIL）：其他任何非 0，或超时。

用法::

    python code/cli.py selfcheck                 # 全套
    python code/cli.py selfcheck --quick         # 只跑 Python 测试 + 三件自审
    python code/cli.py selfcheck --json          # 机器可读摘要（CI 用）
    python code/cli.py selfcheck --only tests    # 只跑一类：tests/node/audit/compile
    python code/cli.py selfcheck --keep-logs     # 保留 temp/selfcheck/ 下的完整日志

失败日志默认写到 `temp/selfcheck/<名称>.log`（`temp/` 是一次性文件区），
终端只打印最后 30 行。退出码：0 = 无失败；1 = 有失败。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import warnings

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'common'))
import paths as WSP  # noqa: E402
import textio  # noqa: E402

PY_TESTS = os.path.join(WSP.CODE, 'tests')
PLUGIN = os.path.join(WSP.CODE, 'plugins', 'anki-workspace')
NODE_TESTS = os.path.join(PLUGIN, 'test')
LOG_DIR = os.path.join(WSP.TEMP, 'selfcheck')

ANKI_API = os.path.join(WSP.COMMON, 'anki_api.py')
TEXTIO = os.path.join(WSP.COMMON, 'textio.py')
CLI = os.path.join(WSP.CODE, 'cli.py')

#: 可选依赖缺失的判据 —— 只认「ImportError / ModuleNotFoundError」，
#: 且必须出现在输出里；不要吞掉真正的语法错误或断言失败。
_SKIP_IMPORT = re.compile(r'(ModuleNotFoundError|ImportError):')
#: compile 检查不进入的目录（数据、归档、依赖、生成物）。
_SKIP_DIRS = {'__pycache__', 'archive', 'node_modules', 'pylibs', 'data',
              'output', 'subtitles', 'temp', '.git', 'textio_migration_backup'}
#: 单条测试的默认超时（秒）。全部测试都是离线秒级；给足余量防卡死。
DEFAULT_TIMEOUT = 180


class Item:
    def __init__(self, group, name, status, seconds=0.0, detail='', log=''):
        self.group = group
        self.name = name
        self.status = status          # PASS / SKIP / FAIL
        self.seconds = seconds
        self.detail = detail
        self.log = log

    def as_dict(self):
        return {'group': self.group, 'name': self.name, 'status': self.status,
                'seconds': round(self.seconds, 2), 'detail': self.detail,
                'log': os.path.relpath(self.log, WSP.ROOT).replace('\\', '/')
                if self.log else ''}


def _rel(path):
    return os.path.relpath(path, WSP.ROOT).replace('\\', '/')


def _save_log(name, text):
    os.makedirs(LOG_DIR, exist_ok=True)
    safe = re.sub(r'[^0-9A-Za-z_.-]+', '_', name)
    path = os.path.join(LOG_DIR, safe + '.log')
    textio.write_text(path, text)
    return path


def _tail(text, n=30):
    lines = (text or '').splitlines()
    return '\n'.join(lines[-n:])


def _run(cmd, cwd=None, timeout=DEFAULT_TIMEOUT):
    t0 = time.time()
    try:
        proc = textio.run(cmd, cwd=cwd or WSP.ROOT, timeout=timeout)
        out = (proc.stdout or '') + (proc.stderr or '')
        return proc.returncode, out, time.time() - t0
    except subprocess.TimeoutExpired as exc:
        out = ''
        for stream in (exc.stdout, exc.stderr):
            if isinstance(stream, bytes):
                out += stream.decode('utf-8', 'replace')
            elif stream:
                out += stream
        return 124, out + '\n(超时 %ss)' % timeout, time.time() - t0
    except FileNotFoundError as exc:
        return 127, str(exc), time.time() - t0


def _judge(group, name, rc, out, seconds, timeout=DEFAULT_TIMEOUT):
    # 只有非 0 / 跳过才落日志：全绿时不往 temp/ 里堆 50 份 "PASS"。
    log = _save_log('%s_%s' % (group, name), out) if rc != 0 else ''
    if rc == 0:
        return Item(group, name, 'PASS', seconds, '', log)
    if rc == 124:
        return Item(group, name, 'FAIL', seconds, '超时 %ss' % timeout, log)
    if _SKIP_IMPORT.search(out):
        m = _SKIP_IMPORT.search(out)
        line = ''
        for ln in out.splitlines():
            if _SKIP_IMPORT.search(ln):
                line = ln.strip()
                break
        return Item(group, name, 'SKIP', seconds,
                    '可选依赖缺失（%s）' % (line or m.group(0)), log)
    detail = ''
    for ln in reversed(out.splitlines()):
        if ln.strip():
            detail = ln.strip()[:160]
            break
    return Item(group, name, 'FAIL', seconds, detail, log)


# ============================================================================
# 各组检查
# ============================================================================
def check_python_tests(timeout, quiet=False):
    files = sorted(f for f in os.listdir(PY_TESTS)
                   if f.startswith('test_') and f.endswith('.py'))
    if not files:
        return [Item('tests', 'code/tests', 'FAIL', detail='没有找到 test_*.py')]
    items = []
    for i, name in enumerate(files, 1):
        if not quiet:
            print('  [%d/%d] %s ... ' % (i, len(files), name), end='', flush=True)
        rc, out, sec = _run([sys.executable, os.path.join(PY_TESTS, name)],
                            timeout=timeout)
        it = _judge('tests', name, rc, out, sec, timeout)
        items.append(it)
        if not quiet:
            print('%s (%.1fs)' % (it.status, sec))
            if it.status == 'FAIL':
                print(_tail(out, 12))
    return items


def _node_available():
    rc, _out, _sec = _run(['node', '--version'], timeout=20)
    return rc == 0


def check_node_tests(timeout, quiet=False):
    if not os.path.isdir(NODE_TESTS):
        return []
    files = sorted(f for f in os.listdir(NODE_TESTS) if f.endswith('.test.mjs'))
    if not files:
        return []
    if not _node_available():
        return [Item('node', 'node', 'SKIP', detail='没有找到 node（跳过 4 个 .mjs）')]
    # node --check：三个入口文件先做语法门禁
    items = []
    for name in ('index.js', 'client.js', os.path.join('lib', 'core.js')):
        path = os.path.join(PLUGIN, name)
        if not os.path.isfile(path):
            continue
        if not quiet:
            print('  [check] %s ... ' % name, end='', flush=True)
        rc, out, sec = _run(['node', '--check', path], timeout=timeout)
        it = _judge('node', 'check_' + name.replace('\\', '_'), rc, out, sec, timeout)
        items.append(it)
        if not quiet:
            print('%s (%.1fs)' % (it.status, sec))
    for i, name in enumerate(files, 1):
        if not quiet:
            print('  [%d/%d] %s ... ' % (i, len(files), name), end='', flush=True)
        # 必须一个文件一个进程：--test-isolation=none 共享模块缓存，
        # 同进程连续 import client.js 会命中旧模块（render.test 会假失败）。
        rc, out, sec = _run(
            ['node', '--test', '--test-isolation=none', os.path.join(NODE_TESTS, name)],
            cwd=PLUGIN, timeout=timeout)
        it = _judge('node', name, rc, out, sec, timeout)
        items.append(it)
        if not quiet:
            print('%s (%.1fs)' % (it.status, sec))
            if it.status == 'FAIL':
                print(_tail(out, 12))
    return items


def check_audits(timeout, quiet=False):
    """三件既有自审；每条都必须退出 0。"""
    specs = [
        ('anki_api_audit', [sys.executable, ANKI_API, 'audit']),
        ('textio_audit', [sys.executable, TEXTIO, 'audit', '--strict']),
        ('cli_list_check', [sys.executable, CLI, 'list', '--check']),
    ]
    items = []
    for name, cmd in specs:
        if not quiet:
            print('  [audit] %s ... ' % name, end='', flush=True)
        rc, out, sec = _run(cmd, timeout=timeout)
        it = _judge('audit', name, rc, out, sec, timeout)
        items.append(it)
        if not quiet:
            print('%s (%.1fs)' % (it.status, sec))
            if it.status == 'FAIL':
                print(_tail(out, 12))
    return items


def _iter_py_files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for fn in filenames:
            if fn.endswith('.py'):
                yield os.path.join(dirpath, fn)


def check_syntax(timeout=None, quiet=False):
    """把活跃代码里的 SyntaxWarning 当错误（不写 pycache）。"""
    bad = []
    n = 0
    t0 = time.time()
    for path in _iter_py_files(WSP.CODE):
        n += 1
        try:
            src = textio.read_text(path, warn=False)
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter('always')
                compile(src, path, 'exec')
            for w in caught:
                if issubclass(w.category, SyntaxWarning):
                    bad.append('%s:%s  %s' % (_rel(path), w.lineno, w.message))
        except SyntaxError as exc:
            bad.append('%s:%s  SyntaxError: %s' % (_rel(path), exc.lineno, exc.msg))
        except OSError as exc:
            bad.append('%s  读不了：%s' % (_rel(path), exc))
    sec = time.time() - t0
    out = '\n'.join(bad) if bad else '编译 %d 个文件，0 个 SyntaxWarning/SyntaxError' % n
    log = _save_log('compile_syntax', out) if bad else ''
    if bad:
        if not quiet:
            print('  [compile] %d 个文件 ... FAIL' % n)
            for ln in bad[:30]:
                print('    ✗ %s' % ln)
        return [Item('compile', 'syntax', 'FAIL', sec, bad[0], log)]
    if not quiet:
        print('  [compile] %d 个文件 ... PASS (%.1fs)' % (n, sec))
    return [Item('compile', 'syntax', 'PASS', sec,
                 '编译 %d 个文件，0 个警告' % n, log)]


# ============================================================================
# 汇总
# ============================================================================
def summarize(items, elapsed, as_json=False):
    passed = [i for i in items if i.status == 'PASS']
    skipped = [i for i in items if i.status == 'SKIP']
    failed = [i for i in items if i.status == 'FAIL']
    if as_json:
        print(json.dumps({
            'ok': not failed,
            'elapsedSeconds': round(elapsed, 2),
            'counts': {'pass': len(passed), 'skip': len(skipped), 'fail': len(failed)},
            'items': [i.as_dict() for i in items],
        }, ensure_ascii=False, indent=1))
        return 0 if not failed else 1

    print()
    print('=' * 88)
    print('自检小结 ｜ %.1fs' % elapsed)
    print('=' * 88)
    print('  ✓ 通过 %d' % len(passed))
    if skipped:
        print('  · 跳过 %d（可选依赖缺失，不算回归）' % len(skipped))
        for it in skipped:
            print('      · %-36s %s' % (it.name, it.detail))
    print('  ✗ 失败 %d' % len(failed))
    for it in failed:
        print('      ✗ %-36s %s' % (it.name, it.detail))
        if it.log:
            print('        日志：%s' % _rel(it.log))
    print()
    if failed:
        print('结论：✗ 有 %d 项失败 —— 先修再收工。' % len(failed))
        return 1
    print('结论：✓ 全部通过%s。' % ('（有 %d 项因缺依赖跳过）' % len(skipped)
                                if skipped else ''))
    return 0


def main():
    ap = argparse.ArgumentParser(
        prog='selfcheck',
        description='一键自检：Python/Node 测试 + 语法警告 + 三件自审')
    ap.add_argument('--quick', action='store_true',
                    help='只跑 Python 测试 + 三件自审（跳过 Node 与语法检查）')
    ap.add_argument('--only', choices=('tests', 'node', 'audit', 'compile'),
                    help='只跑某一类')
    ap.add_argument('--timeout', type=int, default=DEFAULT_TIMEOUT,
                    help='单条超时秒数（默认 %d）' % DEFAULT_TIMEOUT)
    ap.add_argument('--json', action='store_true', help='输出机器可读 JSON')
    ap.add_argument('--keep-logs', action='store_true',
                    help='保留上一轮的失败日志（默认每轮先清空 temp/selfcheck/）')
    a = ap.parse_args()

    # 每次先清掉上一轮的日志，避免把旧失败当成新失败。
    if os.path.isdir(LOG_DIR) and not a.keep_logs:
        for fn in os.listdir(LOG_DIR):
            try:
                os.remove(os.path.join(LOG_DIR, fn))
            except OSError:
                pass

    if not a.json:
        print('=' * 88)
        print('一键自检 ｜ %s ｜ Python %s' % (WSP.ROOT, sys.version.split()[0]))
        print('=' * 88)

    groups = ['tests', 'node', 'audit', 'compile']
    if a.quick:
        groups = ['tests', 'audit']
    if a.only:
        groups = [a.only]

    items = []
    t0 = time.time()
    for g in groups:
        if not a.json:
            print('\n[%s]' % g)
        if g == 'tests':
            items += check_python_tests(a.timeout, quiet=a.json)
        elif g == 'node':
            items += check_node_tests(a.timeout, quiet=a.json)
        elif g == 'audit':
            items += check_audits(a.timeout, quiet=a.json)
        elif g == 'compile':
            items += check_syntax(a.timeout, quiet=a.json)
    return summarize(items, time.time() - t0, a.json)


if __name__ == '__main__':
    sys.exit(main())
