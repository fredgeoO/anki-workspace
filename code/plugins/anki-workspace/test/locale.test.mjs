// Locale wiring test for the Client half.
//
// Regression guard for the "every label shows its raw key" bug: the panel's
// copy comes from the Client locale service, whose `locale` service is
// provided only after an async bootstrap. This test drives `apply` with a
// minimal context and proves that
//   1. both dictionaries reach `locale.register`, and the sidebar label and
//      panel translate instead of echoing keys; and
//   2. a locale service that appears after `apply` is still adopted.

import assert from 'node:assert/strict'
import test from 'node:test'

let captured = null
globalThis.window = {
  __ModuleLoader__: {
    load(spec) {
      captured = spec
    },
  },
}

const React = {
  createElement: (type, props, ...children) => ({ type, props: props || {}, children }),
  Fragment: 'Fragment',
  useState: (initial) => [initial, () => {}],
  useEffect() {},
  useRef: (value) => ({ current: value === undefined ? null : value }),
  useCallback: (fn) => fn,
  useMemo: (factory) => factory(),
}

await import(new URL('../client.js', import.meta.url).href)
const module = captured.factory(() => React)

function fakeLocale() {
  const registered = []
  const dicts = {}
  return {
    registered,
    register(ns, lang, dict) {
      registered.push([ns, lang])
      dicts[lang] = dict
      return () => {}
    },
    bind() {
      return (key) => dicts.zh?.[key] ?? dicts.en?.[key] ?? key
    },
  }
}

function fakeContext(locale) {
  const slots = []
  const ctx = {
    get(name) {
      if (name === 'locale') return locale
      if (name === 'slots') return ctx.slots
      return undefined
    },
    effect(fn) {
      return fn()
    },
    slots: {
      inject(_owner, callback) {
        callback()
      },
      register(options, component) {
        slots.push({ options, component })
        return () => {}
      },
    },
  }
  return { ctx, slots }
}

test('apply registers both dictionaries and translates panel copy', () => {
  const locale = fakeLocale()
  const { ctx, slots } = fakeContext(locale)
  module.apply(ctx)

  assert.deepEqual(locale.registered.sort(), [
    ['anki-workspace', 'en'],
    ['anki-workspace', 'zh'],
  ])

  const sidebar = slots.find((entry) => entry.options.name === 'sidebar.panellist')
  assert.ok(sidebar, 'sidebar entry registered')
  assert.equal(sidebar.options.label(), 'Anki 工作区')

  const main = slots.find((entry) => entry.options.name === 'main')
  assert.equal(main.options.key, 'anki-workspace')
  // The panel component receives the bound translate function.
  const tree = main.component({})
  assert.equal(tree.props.t('panel.title'), 'Anki 工作区')
})

test('a locale service that appears after apply is adopted', () => {
  const late = fakeLocale()
  const pending = []
  const { ctx, slots } = fakeContext(undefined)
  ctx.inject = (deps, callback) => {
    assert.deepEqual(deps, ['locale'])
    pending.push(callback)
  }
  module.apply(ctx)
  assert.equal(pending.length, 1, 'falls back to a dynamic injection')

  pending[0]({ get: (name) => (name === 'locale' ? late : undefined) })
  assert.deepEqual(late.registered.sort(), [
    ['anki-workspace', 'en'],
    ['anki-workspace', 'zh'],
  ])

  const sidebar = slots.find((entry) => entry.options.name === 'sidebar.panellist')
  assert.equal(sidebar.options.label(), 'Anki 工作区')
})

test('card-fix tab labels translate in both languages', () => {
  const locale = fakeLocale()
  const { ctx, slots } = fakeContext(locale)
  module.apply(ctx)

  const main = slots.find((entry) => entry.options.name === 'main')
  const tree = main.component({})
  const t = tree.props.t

  // Chinese translations for the renamed tab and its placeholder card.
  assert.equal(t('tabs.cardFix'), '卡片修正')
  assert.equal(t('card.wordAudio.title'), '单词配音（Word Audio）')
  assert.equal(t('card.fix.title'), '按单词重新生成')
  assert.equal(t('card.wordAudio.plan'), '查候选卡')
  assert.equal(t('card.wordAudio.apply'), '生成 / 更新')
  assert.equal(t('wordAudio.candidates'), '候选卡片')
  assert.equal(t('wordAudio.empty'), '空')
  assert.equal(t('wordAudio.has'), '已有音频')
  // 阶段 2：Sentence HTML 重新生成按钮与候选区文案。
  assert.equal(t('card.fix.htmlBtn'), '重新生成 Sentence HTML')
  assert.equal(t('card.fix.lookup'), '查卡片')
  assert.equal(t('card.fix.wordInput'), '单词名（词典形）')
  assert.equal(t('card.fix.none'), '没找到 Word 等于这个单词、且带 Sentence / AINote / Sentence HTML 的卡')
  assert.equal(t('card.fix.commit'), '真写库（--commit，默认勾选）')
  // 阶段 3：AINote 重新生成按钮与 output 折叠区标题。
  // （2026-12-03：一句卡也支持重写，按钮不再带「（①②）」限定。）
  assert.equal(t('card.fix.ainoteBtn'), '重新生成 AINote')
  assert.equal(t('card.fix.output'), '脚本原始输出')
  // 统一输入 + checkbox + 单按钮 + tooltip。
  assert.equal(t('card.fix.run'), '重新生成')
  assert.equal(t('card.fix.audio'), '音频')
  assert.equal(t('card.fix.force'), '覆盖已有音频')
  assert.match(t('card.fix.wordTip'), /一个输入框/)
  assert.match(t('card.fix.audioTip'), /Word Audio/)
  assert.match(t('card.fix.htmlTip'), /Sentence HTML/)
  assert.match(t('card.fix.ainoteTip'), /AINote/)
  assert.match(t('card.fix.ainoteTip'), /①②/)
  assert.match(t('card.fix.commitTip'), /真写库/)
  assert.match(t('card.fix.runTip'), /只有一张/)
  // 「获取当前单词」按钮（增加例句 + 卡片修正两个输入框共用）。
  assert.equal(t('currentWord.btn'), '获取当前单词')
  assert.match(t('currentWord.tip'), /Word 字段/)
  assert.match(t('currentWord.none'), /复习界面/)
  // Host 半比面板旧时的明确提示（而不是笼统的 unknown method）。
  assert.match(t('panel.stale'), /重装|重启/)
})

test('study analysis tab replaces 每月报告 and its copy is translated', () => {
  const locale = fakeLocale()
  const { ctx, slots } = fakeContext(locale)
  module.apply(ctx)
  const main = slots.find((entry) => entry.options.name === 'main')
  const t = main.component({}).props.t

  assert.equal(t('tabs.report'), '学习分析')
  assert.equal(t('study.title'), '学习分析')
  assert.equal(t('study.refresh'), '刷新数据')
  assert.equal(t('study.report.run'), '生成学习报告')
  assert.equal(t('study.section.speed'), '学习速度')
  assert.equal(t('study.window.d30'), '最近 30 天')
  assert.equal(t('study.col.perDay'), '日均')
  assert.match(t('study.note.window'), /有效天数/)
  assert.match(t('study.def.dedupe'), /词形/)
})

test('edit-example tab is renamed to 修改例句 and its copy is translated', () => {
  const locale = fakeLocale()
  const { ctx, slots } = fakeContext(locale)
  module.apply(ctx)
  const main = slots.find((entry) => entry.options.name === 'main')
  const t = main.component({}).props.t

  assert.equal(t('tabs.editExample'), '修改例句')
  assert.equal(t('card.editExample.title'), '修改例句')
  assert.match(t('card.editExample.desc'), /Jisho/)
  assert.match(t('card.editExample.desc'), /配音/)
  assert.equal(t('card.editExample.lookup'), '查卡片')
  assert.equal(t('card.editExample.listJisho'), '列 Jisho 候选')
  assert.equal(t('card.editExample.save'), '保存例句')
  assert.match(t('card.editExample.withAinote'), /AINote/)
  assert.match(t('card.editExample.translate'), /翻译/)
  assert.match(t('card.editExample.translateTip'), /直译|翻译/)
  assert.match(t('card.editExample.pickHint'), /替换/)
  assert.match(t('card.editExample.remove'), /删除/)
  assert.equal(t('card.editExample.audio'), '音频')
  // 修改例句 tab 的「重新生成例句音频」功能（按现有文本重配 mp3，不动句子）。
  assert.equal(t('card.editExample.regenAudio'), '重新生成音频')
  assert.match(t('card.editExample.regenAudioTip'), /edge-TTS|覆盖/)
  assert.match(t('card.editExample.regenAudioTip'), /\[sound:\]/)
  assert.equal(t('card.editExample.audioResult'), '重新生成音频结果')
  assert.match(t('card.editExample.audioVerified'), /回读/)
  // 旧「增加例句」的 key 不再出现（避免面板显示原始 key）。
  assert.equal(t('tabs.addExample'), 'tabs.addExample')
})
