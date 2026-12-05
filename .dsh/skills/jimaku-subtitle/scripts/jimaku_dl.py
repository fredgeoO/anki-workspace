#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""jimaku_dl.py —— 从 jimaku.cc 按作品+集数下载字幕。

通用部分（找条目 / 鉴权 / 下文件 / size·md5 查重 / 落盘）不依赖任何发布组命名习惯；
「要哪一版」由调用方决定，两条路：
  默认          —— 内置档：只要文件名含 netflix 的日语字幕，缺了退出 3 列替代清单问人。
  --pick <正则> —— 你自己给一个匹配文件名的正则（对全名不区分大小写），命中即下载，
                   不再做 Netflix / 语言过滤——用了 --pick 就是点名，脚本不拦、不问。

用法：
  python jimaku_dl.py --query "Seitokai ni mo Ana wa Aru" --episode 5 --dest "subtitles\\Seitokai ni mo Ana wa Aru!"
  python jimaku_dl.py --entry 12875 --list                      # 先看全量清单再决定 --pick
  python jimaku_dl.py --entry 12875 --dest "subtitles\\Fool Night" --pick "\\[JPN\\]"

退出码：
  0  成功（已下载，或目标文件已存在）
  2  没有任何命中（默认档＝该集尚未入库；--pick 档＝正则没匹配到东西）
  3  默认档：有字幕但没有 Netflix 版本（stdout/stderr 列出可用替代，等用户决定）
  4  未找到条目 —— 需要向用户询问
  1  参数或网络错误

API key 查找顺序：--api-key → $env:DSH_JIMAKU_API_KEY。不要把 key 写进代码或文档。
鉴权是裸 key：Authorization: <key>（加 "Bearer " 前缀会 401）。
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import unicodedata
import urllib.parse
import urllib.request

# 文本 I/O 唯一入口（AGENTS §3.2）：import 这一下就把 stdio 接管成 UTF-8。
# 本脚本在 <工作区>/.dsh/skills/jimaku-subtitle/scripts/，工作区根 = 上四级。
_WS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path.insert(0, os.path.join(_WS, 'code', 'common'))
import textio  # noqa: E402,F401  UTF-8 stdio（幂等）

BASE = 'https://jimaku.cc'
UA = 'anki-workspace-jimaku-fetch/1.0'


def log(msg):
    print(msg, file=sys.stderr)


def resolve_key():
    """读 $env:DSH_JIMAKU_API_KEY。

    本进程没继承到（用户级变量已设但 harness 进程是旧的）时，回查一次 Windows
    User scope——只取环境变量，不读任何文件、不落盘 key。
    """
    v = os.environ.get('DSH_JIMAKU_API_KEY')
    if v:
        return v.strip() or None
    try:
        r = subprocess.run(
            ['powershell', '-NoProfile', '-Command',
             '[Environment]::GetEnvironmentVariable("DSH_JIMAKU_API_KEY","User")'],
            capture_output=True, text=True, timeout=30)
        v = (r.stdout or '').strip()
    except Exception:
        return None
    return v or None


def api_get(url, key, binary=False):
    req = urllib.request.Request(url, headers={
        'Authorization': key,
        'User-Agent': UA,
        'Accept': 'application/octet-stream' if binary else 'application/json',
    })
    resp = urllib.request.urlopen(req, timeout=60)
    data = resp.read()
    if binary:
        return data
    return json.loads(data.decode('utf-8'))


def norm(s):
    s = unicodedata.normalize('NFKC', s).lower()
    return re.sub(r'[\s!！。.、・·:：;；「」『』“”"\'()（）\[\]【】\-_~〜~]+', '', s)


def find_entry(query, key, entry_id=None):
    if entry_id:
        try:
            return api_get(f'{BASE}/api/entries/{entry_id}', key)
        except urllib.error.HTTPError as e:
            log(f'entry {entry_id} 不存在（HTTP {e.code}）')
            return None
    results = api_get(f'{BASE}/api/entries/search?query={urllib.parse.quote(query)}', key)
    if not results:
        return None
    if len(results) == 1:
        return results[0]
    nq = norm(query)
    for e in results:
        for field in ('name', 'english_name', 'japanese_name'):
            v = e.get(field) or ''
            if norm(v) and (nq in norm(v) or norm(v) in nq):
                return e
    log('多个候选条目（用 --entry <id> 指定）：')
    for e in results:
        log(f"  id={e['id']}  {e.get('name')}  /  {e.get('english_name') or ''}")
    return results[0]


NETFLIX = re.compile(r'netflix', re.I)
JAPANESE = re.compile('\u3040-\u309f\u30a0-\u30ff')


def _md5_bytes(data):
    return hashlib.md5(data).hexdigest()


def _md5(path):
    h = hashlib.md5()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def ep_matcher(episode):
    """集数匹配（对文件名的 best-effort）。episode=None 时恒真。

    先剥掉 `SxxExx` / `第N话` 形式的季集号再找裸集数，否则 `E01.副标题含 E02`
    这类文件名会被当成同时属于两集。
    """
    if episode is None:
        return lambda name: True
    ep = int(episode)
    tag_re = re.compile(r'S\d{2}E\d{2,}|S\dE\d+(?!\d)|第\s*\d+\s*[话話话]', re.I)
    bare = re.compile(
        rf'(?:^|[\s\-_])(?:{_num(ep)})(?=$|[\s\-_.（【\[(])'
    )

    def match(name):
        for m in tag_re.finditer(name):
            t = m.group(0)
            if re.search(rf'E{ep:02d}(?!\d)', t, re.I) or re.search(rf'E{ep}(?!\d)', t, re.I) \
                    or re.search(rf'第\s*0?{ep}\s*[话話话]', t):
                return True
        return bool(bare.search(tag_re.sub(' ', name)))

    return match


def _num(ep):
    """裸集数写法：1 / 01（0 开头时不能再跟数字）。"""
    return f'0?{ep}' if ep >= 10 else f'(?:{ep}|0{ep})'


def pick_files(files, episode, pick_re, lang):
    """返回要下载的清单。

    --pick：只要文件名匹配正则（不区分大小写）就下载，不做 Netflix / 语言判断。
    默认档：Netflix 日语优先；others 是「同集非 Netflix」的替代清单（供退出码 3 报告）。
    """
    sub = ep_matcher(episode)
    subs = [f for f in files
            if f['name'].lower().endswith(('.srt', '.ass', '.vtt')) and sub(f['name'])]

    if pick_re is not None:
        return [f for f in subs if pick_re.search(f['name'])], [], 'pick'

    def keep(f):
        n = f['name'].lower()
        if lang and lang != 'any' and f'.{lang}' in n.replace('[', '.').replace(']', ''):
            return True
        return bool(JAPANESE.search(f['name']))

    netflix = [f for f in subs if NETFLIX.search(f['name']) and keep(f)]
    others = [f for f in subs if not NETFLIX.search(f['name']) and keep(f)]
    return netflix, others, 'default'


def main():
    ap = argparse.ArgumentParser(description='Download subtitles from jimaku.cc')
    ap.add_argument('--query', help='作品名（罗马字/日文/英文均可，模糊搜索）')
    ap.add_argument('--entry', type=int, help='jimaku entry id（与 --query 二选一）')
    ap.add_argument('--episode', type=int, help='集数（TV 条目必填；省略＝该条目全部字幕）')
    ap.add_argument('--dest', required=True, help='保存目录（工作区内）')
    ap.add_argument('--lang', default='ja', help='默认档的语言过滤，默认 ja；any 关闭')
    ap.add_argument('--pick', metavar='REGEX',
                    help='自选正则（对文件名不区分大小写），命中即下载，绕过 Netflix/语言过滤')
    ap.add_argument('--any', action='store_true', help='默认档：没有 Netflix 版时下载任意日语替代')
    ap.add_argument('--list', action='store_true', help='只列可用文件，不下载')
    ap.add_argument('--api-key', help='jimaku API key（默认读 $env:DSH_JIMAKU_API_KEY）')
    args = ap.parse_args()

    key = args.api_key or resolve_key()
    if not key:
        log('缺少 API key：设 $env:DSH_JIMAKU_API_KEY（用户级）或 --api-key')
        return 1
    if not args.query and not args.entry:
        log('需要 --query 或 --entry')
        return 1

    pick_re = None
    if args.pick is not None:
        try:
            pick_re = re.compile(args.pick, re.I)
        except re.error as e:
            log(f'--pick 正则无效：{e}')
            return 1

    entry = find_entry(args.query or '', key, args.entry)
    if not entry:
        log(f'jimaku 上找不到条目：{args.query!r}')
        return 4
    eid = entry['id']
    log(f"entry {eid}: {entry.get('name')} / {entry.get('english_name') or ''} "
        f"(japanese: {entry.get('japanese_name') or ''})")

    # 服务端 ?episode= 只是 best-effort：一律拉全量，自己按文件名匹配，结果更稳。
    try:
        files_all = api_get(f'{BASE}/api/entries/{eid}/files', key)
    except Exception as e:
        log(f'files ERR {e}')
        return 1
    picked, others, mode = pick_files(files_all, args.episode, pick_re, args.lang)

    if args.list:
        print(json.dumps({'entry': eid, 'mode': mode, 'picked': picked,
                          'others': others,
                          'all': [{'name': f['name'], 'size': f['size']} for f in files_all]},
                         ensure_ascii=False, indent=1))
        return 0 if (picked or others) else 2

    if not picked:
        if mode == 'pick':
            log(f'--pick {args.pick!r} 没有匹配到文件（第 {args.episode} 集）。可先 --list 看全量清单。')
            return 2
        if not others:
            log(f'第 {args.episode} 集在 jimaku 上还没有任何字幕文件（entry {eid}）。')
            return 2
        if not args.any:
            log('该集没有 Netflix 字幕。可用替代：')
            for f in others:
                log(f"  {f['name']}  ({f['size']} bytes)")
            log('需要替代请带 --any 重跑（或 --pick 自选正则），或向用户确认要哪一种。')
            return 3
        picked = others

    dest = __import__('pathlib').Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)

    saved, skipped, dedup = 0, 0, 0
    seen = {}          # (size, md5) -> 已保存的文件名
    for p in dest.glob('*'):
        if p.is_file() and p.suffix.lower() in ('.srt', '.ass', '.vtt'):
            try:
                seen[(p.stat().st_size, _md5(p))] = p.name
            except OSError:
                pass
    for f in picked:
        out = dest / f['name']
        if out.exists() and out.stat().st_size == f['size']:
            log(f'skip（已存在）: {out.name}')
            skipped += 1
            continue
        data = api_get(f['url'], key, binary=True)
        sig = (len(data), _md5_bytes(data))
        twin = seen.get(sig)
        if twin and twin != out.name:
            log(f'dedup（内容与已有文件相同，跳过）: {out.name} ≡ {twin}')
            dedup += 1
            continue
        out.write_bytes(data)
        seen[sig] = out.name
        ok = 'OK' if len(data) == f['size'] else f"大小不符（{len(data)} != {f['size']}）"
        log(f'saved: {out.name}  {len(data)} bytes  {ok}')
        saved += 1
    print(json.dumps({'entry': eid, 'mode': mode, 'saved': saved, 'skipped': skipped,
                      'dedup': dedup}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
