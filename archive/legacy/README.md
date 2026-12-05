# archive/legacy —— 已退场的代码孤岛

> 状态：deprecated ｜ 最后核实：2026-12-05

这里只放**不再日常运行、也不再被活跃代码 import** 的历史脚本。保留是为了查旧账
（复盘某次修复、复现一份旧报告），**不保证能直接跑**；需要时先读脚本自己的 docstring。

| 目录 | 原位置 | 为什么搬走 |
|---|---|---|
| `oneshot/` | `code/oneshot/` | 13 个一次性探针/修复/迁移脚本，没有上下游依赖，长期积压；其中两个脚本的 docstring 还带着 `"\A"` 无效转义，会让 `selfcheck` 的语法门禁一直红。 |
| `anki_analyze/` | `code/analysis/anki_analyze/` | 18 个离线诊断脚本 + 历史 dump，读同目录的 `collection_snapshot.anki2`（该文件早就不存在），是「唯一 Anki 访问点」的已知例外孤岛。 |

搬走后：

- `anki_api.py audit` 不再把它们算进「第二期待办」（`archive/` 按定义不扫）。
- `doctor` 的废弃符号扫描不再进入这两个目录。
- `selfcheck` 只编译 `code/` 下的活跃代码，语法门禁不会被历史脚本的转义警告拖红。

**不要**往这里加新东西。新的「跑一次就完成」的活儿放 `temp/`，用过即清；
确认要长期保留的实验放 `archive/experiments/`，并在那边登记。
