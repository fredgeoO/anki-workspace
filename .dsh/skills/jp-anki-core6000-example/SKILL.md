---
name: jp-anki-core6000-example
description: anki-workspace 的**日常任务 ③ · 按需补例句**：给用户点名的词（core6000 ＋ 素材生词两个卡组自动查找）补第二条例句（新句 + 振假名 + 合并讲解 + edge-TTS 配音），固定 gen → tts → apply 流程。**新例句一律取自 jisho.org 的真实语料（Tatoeba / Jreibun），不是模型造的**；模型只写中文翻译与 ② 讲解。**这是「按需」能力，不是全量补全。** 用户对自己记不住的词点名要一句不同语境的例句，脚本给这些卡补上第二条例句，并把它和已有讲解合成 ①②两段。当用户说「这几个词我记不住，给我加一句例句」「把今天答得不好的词挑几个补一句例句」「这个词要补例句」「例句不要模型编、去 jisho 找真的」时加载本技能。**不含**每日讲义、弱项分析、每集素材流水线——那些在各自独立的技能里。仅适用于 anki-workspace。
---

# 日语 Anki 日常链路 ③ · 按需补例句（core6000 ②）

本技能覆盖**一件事**：给用户点名的 core6000 词补第二条例句 + 振假名 + 合并讲解 + 配音。

## 零、例句从哪来：Jisho，不是模型

**新例句必须是真实语料。** `gen` 先用 `code/tools/jisho_example.py` 抓 jisho.org 的
Sentence 搜索结果（Tatoeba 日常口语 / Jreibun 教材书面），按下面四道机械闸门挑一条：

1. 振假名结构合格（`ruby_ok`：去 ruby 后与句子逐字一致、每个汉字都有 `<rt>`）；
2. 句子里**真的含目标词**（`target_forms` 命中，不是 Jisho 的模糊命中）；
3. 长度进闸门区间（6–45 字）；
4. 与卡上第一句的字符相似度 **< 0.72**（挡住「只换主语/时间」的换皮句）。

挑中的句子与振假名被**钉死**写进 payload 的 `sentence_source`，模型只负责 `cn2`、
`new_word_gloss`、`grammar2/conjugation2/context2/contrast`。模型若改写了那句，脚本
**按 Jisho 原句写回**并记一条 `sentence_overridden` 警告；闸门 1–4 再拿覆盖后的句子判一次，
所以库里不会出现「模型自己编的第 2 句」。

- **零候选 = 这张卡失败**：Jisho 没返回 / 过滤后 0 条 / 都不合格时，`gen` 不调模型、
  直接把这张卡记为失败（`data/core6000/gen/<noteId>_out.json` 里写 `jisho 零候选`）。
  **不要**为了「让它过」去加 `--allow-model-sentence`——那是显式的降级开关，
  要不要用是用户的决定：**停下来问用户**，或者请他换个词。
- **候选缓存**：`data/core6000/jisho/<noteId>.json`。Jisho 的 robots.txt 要求
  crawl-delay 40s，所以**一张卡只抓一页**，重跑 gen / 重试都读缓存；`--refresh-jisho` 才重抓。
- 抓句与选句的通用逻辑、失败口径见技能 `jisho-example`（同一个工具，本技能只做「落进卡里」这件事）。

## 一、核心契约

**这是「按需」能力，不是全量补全。** 用户对自己**记不住的** core6000 词，额外要一句**不同语境**的例句来帮助记忆。6000 张里绝大多数一直是**单例句**，这是正常状态，**不要去"补齐"它**。脚本在没有目标选择器时也会拒绝全量跑（要全量必须显式 `--all`）。

它只碰这 5 个字段，而且只写「真的坏了」的那几个（`Word` / `Transliteration` / `Meaning` / `Part of Speech` / `Index` / 音调字段一个字不动，也不加标签、不动 deck 与 `due`）：

| 字段 | 变成 |
|---|---|
| `Sentence` | `原句<br><br>新句`（两句；**新句逐字来自 Jisho**） |
| `Sentence HTML` | 两句的振假名（**每个汉字都有 ruby**），外层包裹沿用原卡形态（新句振假名来自 Jisho，不是模型渲染） |
| `Sentence Translation` | `原译<br><br>新译` |
| `AINote` | 沿用原卡版式，每个板块变成 `① 原句` + `② 新句`（原句讲解**逐字保留**） |
| `Sentence Audio` | 原有音频 + `[sound:core6000-<noteId>-sentence-2.mp3]`（新句的 edge-TTS） |

> **已有两句话的卡只补振假名**：第二句是卡里既有的，其余 4 个字段没有新内容可写，一律**逐字不动**（卡上原有的 ①② 讲解、`<ul><li>` 排版都是原作者的版式，脚本不重排）。

## 二、固定流程：gen → tts → apply

```powershell
$WS  = "<工作区根>"
$PY  = "python"
$EXE = "$WS\code\execution\core6000"
```

### 3.1 三步固定顺序，每步都带上同一套选择器

```powershell
# Jisho 取真实新句 → 本地模型写 ② → data/core6000/gen/<noteId>_out.json
& $PY "$EXE\core6000_example.py" gen   --words "徹夜,適当,残り"

# edge-TTS → output/audio/core6000/（不碰 Anki）
& $PY "$EXE\core6000_example.py" tts   --words "徹夜,適当,残り"

# 真写（直接带 --commit；写前自动落 backup_<时间戳>.json，写后自动回读校验）
& $PY "$EXE\core6000_example.py" apply --words "徹夜,適当,残り" --commit
#   ★ 2026-11-09 起不再先演练：用户定的规矩是「不用演练，直接写入」。
#     例句来源与换皮判断已由 gen 阶段的闸门 1–4 兜住；apply 的 --commit 仍是唯一真写开关。
#   ★ Agent 工具 anki_add_example 同口径：**默认真写**（apply 自动带 --commit），
#     只有显式 commit=false 才演练。
#   写完对一下输出里的「Jisho 新句（来源）」行与回读校验结论即可。

# 反悔：按 backup 逐条还原那 5 个字段（媒体不删）
& $PY "$EXE\core6000_example.py" revert --commit
```

### 3.2 Jisho 相关开关（只在 gen 上）

| 参数 | 作用 |
|---|---|
| `--refresh-jisho` | 忽略 `data/core6000/jisho/<noteId>.json`，重新抓 Jisho 一页（换掉了缓存才用） |
| `--jisho-timeout` | Jisho HTTP 超时秒数（默认 30） |
| `--no-dict` | 振假名渲染时不拿 JMdict 否决 Jisho 被截断的读音（一般不用） |
| `--list-jisho` | 只列出选中卡的 Jisho 候选清单（编号/字数/来源/句子），不调模型、不落 out；配合 `--jisho-pick` 使用：先 list 看编号，再 pick 指定 |
| `--jisho-pick N` | 用第 N 条 Jisho 候选（1 起，编号与 `--list-jisho` 一致）；**手动选择强制生效**：绕过含目标词 / 长度 / 相似度 / 振假名等自动筛选，闸门 1/2 也不再拦；已有合格产出若用的是别的句子会重新生成；某张卡没有第 N 条候选时**跳过该卡**并写明原因（不换别的句子、不算失败），只有全部卡都越界才失败。**按词选会命中同读音的多张卡，建议先 list 拿 noteId，再用 `--note-ids` 锁定**。省略（默认 0）= 自动挑选 |
| `--jisho-max-len N` | 只保留去空白后 ≤N 字的 Jisho 候选（仍受下限 6 字约束）；影响 `--list-jisho` 的清单和自动/`--jisho-pick` 的选句范围。默认不启用 |
| `--allow-model-sentence` | ★ 降级开关：Jisho 零候选时允许退回模型造句。**默认关；要用先问用户** |

### 3.3 「只针对我记不住的」入口：直接吃今天/近几天的弱项

```powershell
& $PY "$EXE\core6000_example.py" gen --from-weak --days 3 --rating again
#   内部跑 code/analysis/today_weak.py --plain --days 3 --rating again，取它的 stdout 词表
```

## 三、目标选择器（按优先级取**第一个**给出的；gen/tts/apply 必须有其一）

| 选择器 | 说明 |
|---|---|
| `--note-ids` | Anki 的 noteId |
| `--words` | 比 Word 字段（退回 Transliteration），忽略大小写与空格。**在 core6000 ＋ 素材生词两个卡组里找**（见下） |
| `--from-file` | 一行一个词或 noteId（# 注释与空行忽略） |
| `--from-weak` | 今天/近几天的弱项词（跑 today_weak.py 取词表） |
| `--query` | 任意 Anki 查询，如 `tag:待补例句`；缺 deck/note 过滤时补「两牌组 OR + 模型」 |
| `--all` | 显式全库（core6000 ＋ 素材生词 ≈1.6 万张，只读体检/批量补时才用） |
| `--only` + `--limit` | 范围过滤 + 最多做几张 |

> **点名的词不一定在 core6000**（2026-11-09 定的规矩）：素材生词卡组（`0-素材生词`）用的是
> 同一个笔记类型、同一套字段，用户点名的词常常只存在于那边（例：アップ 只在 `0-素材生词`）。
> 所以搜索范围是 **core6000 ＋ 素材生词** 两个卡组（牌组名正本在 `code/common/jp_decks.py`），
> 点名的词在哪边就自动命中哪边——不要因为「这词不在 core6000」就说找不到卡。
> 回归测试：`code/tests/test_core6000_deck_scope.py`。

没有目标选择器时：`gen/tts/apply` 直接拒绝并打印选择器清单（不默认全量；要全量必须显式 `--all`，或用 `--only SCOPE --limit N` 限定规模）。只有 `scan`（体检）和 `status`（看进度）能不带选择器跑。

## 四、范围 `--only`（默认**不含** not-merged）

| 范围 | 说明 |
|---|---|
| `missing-sentence` | `Sentence` 只有 1 块 → 从 **Jisho** 取第 2 句（真实语料，不是造句） |
| `missing-ruby` | `Sentence HTML` 有汉字但没有振假名 / 为空 → 模型补振假名（`missing-ruby` 不涉及造句，句子本来就在卡上） |
| `not-merged` | 已有 2 句但 AINote 里没有 ①② 合并 → **① 也由模型产出**（提示词已给 `core1`/`grammar1`/`conjugation1`/`context1`）；显式给了才跑 |

> `not-merged` 只重写 `AINote`，`Sentence` / `Sentence HTML` / 译文 / 音频不动；默认范围仍不含它
> （已有两句、AINote 已合并的卡必须是 no-op）。插件【卡片修正】的 AINote 目标复用同一份
> 提示词与 `render_ainote`，入口是 `code/execution/note_regen.py`（按卡上现有两句重写，不抓 Jisho）。

## 五、规范与契约文档

- 契约文档（唯一接口契约，改接口先改它）：`docs/core6000-example-design.md`
- 模型侧规范（另一个文件，本脚本只读）：`code/execution/core6000/core6000_example_prompt.md`
- 用户的原始教学规范：`docs/japanese-word-example-teaching.md`

## 六、与每日讲义的关系

`today_new.py` 会把 core6000 卡的例句照 `Sentence` 字段展开进讲义（两句就显示两句）。所以补过例句的词，第二天讲义的例句栏自然就是两句，**不需要为它改讲义链路**。

## 七、收工汇报

- 点名的词 → 每张卡 `gen` 的 **Jisho 选句**（句子 + 语料来源 + Jisho 详情链接）与闸门结果 →
  `apply --commit` 写了哪几个字段、回读校验结论 → `backup_<时间戳>.json` 路径。
- 有卡因为 **Jisho 零候选**而失败时，把句子空缺的原因和已尝试的查询条件写清楚，
  并问用户：是换个词，还是显式允许 `--allow-model-sentence`。**不要自己替他降级。**
- 若这次补例句的词来自弱项，注明是 `--from-weak` 选出来的（弱项 → 补例句 的联动）。

---

**本技能只做核心6000 补例句。** 每日讲义 → `jp-anki-daily-lesson`；弱项分析 → `jp-anki-daily-weak`；每集素材流水线 → `jp-anki-triage` / `jp-anki-generate` / `jp-anki-mine` / `jp-anki-audio`（阶段 3「激活」已退场，新卡位置由 Anki 插件 jiten_reorder 负责）。
