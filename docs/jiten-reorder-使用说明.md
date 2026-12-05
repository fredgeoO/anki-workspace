# 插件 `jiten_reorder`：新卡按 `JitenAnimeRank` 排位置

> 状态：active ｜ 最后核实：2026-12-01

**功能仍在，且是「按词频排新卡位置」的唯一入口。** 插件源码正本
[data/anki_addon/jiten_reorder/](../data/anki_addon/jiten_reorder)（`__init__.py` + `config.json`
+ `manifest.json`）与安装包 `jiten_reorder.ankiaddon`；行为、`config.json` 键与安装步骤直接看源码。

要点：

- **做什么**：把配置牌组里 `is:new` 卡的 `cards.due` 写成笔记字段（默认 `JitenAnimeRank`，
  空/非数字 → `999999`）的数值——Anki 按 due 升序出卡，词频高的先学。复习卡一律不碰；
  幂等，无输出即没问题。
- **作用牌组**（2026-12-01 起，见下）：`0-素材生词`、`1-高频日语单词 6000`、`2-考级词汇`。
  三个牌组共用同一套 JAR 标尺，所以在父牌组 `0-词汇` 里一起学时也按词频交错出卡。
  `3-专有词汇` 没有 JAR 字段、`4-今天词汇` 由每日打标流程管，都不在重排范围内。
- **触发**：打开配置自动跑（`autoRun: true`）＋工具菜单「按 JitenAnimeRank 重排新卡位置」手动跑。
- **性能**：读走一条 `cards join notes` 批量查询，写走 `executemany`；全部一致时只读不写，
  所以每次启动的开销只和「新卡张数」有关，跟「改了没」无关。批量路径不可用时自动退回
  旧版逐张 ORM，行为不变只是慢。
- **反悔**：每次真改位置前把旧 `due` 存进插件目录 `due_backup.json`；工具菜单
  「撤销上次 JitenAnimeRank 重排」一次性写回并删掉备份。只动排序键，从不改字段本身。
- **安装/更新**：Anki → 附加组件 → 从文件安装 `jiten_reorder.ankiaddon`，**必须重启 Anki**。
  也可以直接把 `__init__.py` / `config.json` / `manifest.json` 拷进 `addons21/jiten_reorder/`。
  `addons21` 在工作区外，沙箱需一次越权写；以工作区内源码为准。
- **背景与原则**：[ADR：`JitenAnimeRank` 只作注解，顺序一律看 `cards.due`](decisions/2026-10-jitenanimerank仅作注解.md)。
  `JitenGlobalRank` 只作注解，本插件不读它。

## 2026-12-01：从「只排素材生词」扩到三个词汇牌组

用户要求把重排逻辑也用在 `1-高频日语单词 6000` 与 `2-考级词汇`。改动：

1. `config.json` 的 `decks` 加上两个牌组；`DEFAULT_DECKS` 同步（首次装、没有 config 时也对）。
2. 读路径改批量 SQL（原来逐张 `get_card()` + `note()`，两个牌组 11,278 张新卡会让每次启动变慢）。
3. 写路径改 `executemany`，失败退回逐张 ORM。
4. 新增旧位置备份与「撤销上次重排」菜单项。
5. 菜单名去掉「素材生词」限定。

**首次生效那一次**：高频 3,234 张 + 考级 8,044 张 = 11,278 张新卡的 `due` 会被改写
（之前它们的位置不是 JAR）。材料生词 10,221 张已经是 JAR，不改。之后每次启动都是零写入。

## 已退场的旧做法

- **脚本直写 due**（`reposition.py --commit`）：这版 AnkiConnect 下 `due` 是 protected，
  `--commit` 不可能成功——见 [deprecated.md §11](deprecated.md)。
  `reposition.py` 只剩 `--check` 只读体检可用。
- **阶段三 activate**（`vocab reorder-jiten` → `activate.py apply --global`）：2026-10-12 退役，
  见 [deprecated.md §6](deprecated.md)。ImmersionKit 批量跑一律 `write --no-order`，新卡 due 交给本插件。
