// Offline render smoke test for the panel's structured result views.
//
// The Client half is a ModuleLoader script, not an ES module, so this test
// installs a capturing `window.__ModuleLoader__` first, then imports the file
// and calls the result components with a tiny React stub. It catches the
// class of bug a browser would hit immediately (undefined field, bad child,
// missing hook) without needing a browser or a DOM.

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
await import(new URL('../client.js', import.meta.url).href)

function element(type, props, ...children) {
  const normalized = children.length === 0
    ? undefined
    : children.length === 1 ? children[0] : children
  if (typeof type === 'function') {
    const next = Object.assign({}, props || {})
    if (normalized !== undefined) next.children = normalized
    return type(next)
  }
  return { type, props: props || {}, children: normalized }
}

const React = {
  createElement: element,
  Fragment: 'Fragment',
  useState(initial) {
    return [typeof initial === 'function' ? initial() : initial, () => {}]
  },
  useEffect() {},
  useRef(value) {
    return { current: value === undefined ? null : value }
  },
  useCallback(fn) {
    return fn
  },
  useMemo(factory) {
    return factory()
  },
}

const components = captured.factory((name) => {
  assert.equal(name, 'react')
  return React
}).__components

function textOf(node) {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(textOf).join(' ')
  return textOf(node.children)
}

function nodesOf(node, out = []) {
  if (node == null || typeof node !== 'object') return out
  if (Array.isArray(node)) {
    for (const child of node) nodesOf(child, out)
    return out
  }
  out.push(node)
  nodesOf(node.children, out)
  return out
}

const t = (key) => key

const todayValue = {
  ok: true,
  exitCode: 0,
  result: {
    schema: 1,
    tool: 'today-new',
    source: 'subtitles/作品/第01集.srt',
    generated_at: '2026-11-03T20:00:00',
    commit: false,
    dry_run: true,
    window: { episodes: 1, season: false, labels: ['第01集'] },
    counts: { candidates: 203, picked: 10, notes: 11, ranked_by: 'llm' },
    ranking: { by: 'llm', calls: 1, secs: 2.3, cached: false },
    formula: { mu: 0.3, lam: 0.3 },
    plan: { old: 47, keep: 1, remove: 46, add: 10 },
    picked: [{
      word: 'お客様',
      reading: 'おきゃくさま',
      pos: '名词',
      level: '素材生词',
      jiten: 1901,
      occurrences: 16,
      episodes: 1,
      score: 3.87,
      why: '剧情核心',
      notes: [1, 2],
      first: { text: '愛すべきお客様に最高の笑顔を' },
      sense_repaired: true,
    }],
    pending: [{ word: 'だけ', reading: 'だけ', occurrences: 4 }],
    dropped: [{ word: '払う', noteId: 1, reason: '已不是新卡' }],
    dropped_sense: [{
      word: '頭', card_meaning: '首领', sense_gloss: '头', why: '义项对不上',
    }],
    sense_repaired: [
      { word: '顔', ok: true, why: '已补例句' },
      { word: '手', ok: false, why: '修不好' },
    ],
    skipped: { no_rank: 0, no_notes: 194, reading: 3, phrases: 0, unranked: 2 },
    write: { committed: false, verified: null, removed: 0, added: 0, tagged: 0 },
    artifacts: null,
  },
}

const coverValue = {
  ok: true,
  result: {
    schema: 1,
    tool: 'vocab-cover',
    label: 'subtitles/作品/第01集.srt',
    generated_at: '2026-11-03T20:00:00',
    chars: 1234,
    tokens: 456,
    types: 123,
    cover_all: {
      core: 0.5, corejlpt: 0.55, deck: 0.82, known: 0.71, mature: 0.5,
      understood_lenient: 0.94, understood: 0.9, oov: 0.1, proper: 0.01,
    },
    cover_vocab: {
      core: 0.6, corejlpt: 0.65, deck: 0.88, known: 0.78, mature: 0.55,
      understood_lenient: 0.96, understood: 0.92, oov: 0.12, proper: 0.02,
    },
    cover_learnable: {
      core: 0.7, corejlpt: 0.75, deck: 0.9, known: 0.8, mature: 0.6,
      understood_lenient: 0.97, understood: 0.93, oov: 0.15, proper: 0.03,
    },
    comprehension: { by_understood: 0.94, by_understood_listening: 0.91 },
    sentences: { sentences: 40, full: 0.7, lenient_l: 0.9 },
    reach: {
      core6000: { seen: 40, deck_total: 5894, seen_ratio: 0.0068, new_to_me: 3 },
      jlpt: { seen: 12, deck_total: 10529, seen_ratio: 0.0011, new_to_me: 1 },
      deck: { seen: 52, deck_total: 21124, seen_ratio: 0.0025 },
    },
    oov: [['放課後', 3], ['屋上', 1]],
    untackled: [['銀河', 'core', 2]],
    summary: {
      chars: 1234, tokens: 456, types: 123, deck: 0.82, known: 0.71,
      mature: 0.5, understood: 0.94, strict: 0.9, comprehension: 0.94,
      sentence_full: 0.7, sentence_lenient: 0.9, oov_types: 2,
      untackled_types: 1, deck_total: 21124, deck_seen: 52,
    },
    screen: {
      candidates: 2,
      ranked_by: 'llm',
      words: [{
        word: '放課後', reading: 'ほうかご', pos: '名詞', occurrences: 3,
        why: '日常对话高频', first: '放課後の屋上で',
      }],
    },
  },
}

const reportValue = {
  ok: true,
  skipped: true,
  reason: '本月报告已生成（每月一次；force=true 可重建）',
  month: '2026-11',
  reportPath: 'output/reports/ankir/monthly-2026-11.json',
  bytes: 501,
  mtime: '2026-11-03T11:38:32.000Z',
  report: {
    total_cards: 42377,
    total_notes: 39849,
    total_decks: 25,
    total_reviews: 57669,
    new_cards: 35150,
    learning_cards: 0,
    review_cards: 7227,
    suspended_cards: 12,
    buried_cards: 0,
    mature_cards: 5929,
    young_cards: 1298,
    mature_percent: 82.04,
    first_review: '2026-06-09',
    last_review: '2026-11-03',
    days_studied: 148,
    avg_reviews_per_day: 389.7,
    retention_rate: 82.3,
    total_time_hours: 325.2,
    current_streak: 148,
    longest_streak: 148,
  },
}

const studyValue = {
  ok: true,
  profile: {
    schema: 1,
    generated_at: '2026-11-22T19:30:00+08:00',
    data: {
      source: 'live',
      data_through: '2026-11-22 12:53',
      cards: 42377,
      notes: 39849,
      reviews: 64771,
      days_since_first_review: 167,
    },
    vocabulary: {
      studied_words: 3922,
      all_words: 22337,
      unstudied_words: 18415,
      mature_words: 3191,
      young_words: 731,
      notes_total: 27206,
      duplicate_words: 4723,
      by_deck: [{
        deck: '0-日本语学习::0-词汇::0-素材生词',
        notes: 10556, words: 10556, studied_words: 334, mature_words: 219,
      }],
      by_jiten_band: [{ band: '≤3000', all: 2509, studied: 1845, mature: 1591 }],
      by_jlpt: [{ level: 'N5', all: 794, studied: 794, mature: 782 }],
      by_core_band: [{ band: '1k', all: 986, studied: 986, mature: 962 }],
      maturity_depth: [{ band: '21–89 天', words: 1379 }],
    },
    speed: {
      windows: [
        { id: '1d', days: 1, covered_days: 1, new_words: 9, per_day: 9, per_week: 63, per_month: 270 },
        { id: '7d', days: 7, covered_days: 7, new_words: 45, per_day: 6.43, per_week: 45, per_month: 192.86 },
        { id: '14d', days: 14, covered_days: 14, new_words: 116, per_day: 8.29, per_week: 58, per_month: 248.57 },
        { id: '30d', days: 30, covered_days: 30, new_words: 281, per_day: 9.37, per_week: 65.57, per_month: 281 },
        { id: '90d', days: 90, covered_days: 90, new_words: 1805, per_day: 20.06, per_week: 140.39, per_month: 601.67 },
        { id: '180d', days: 180, covered_days: 167, new_words: 3922, per_day: 23.49, per_week: 164.4, per_month: 704.55 },
        { id: '365d', days: 365, covered_days: 167, new_words: 3922, per_day: 23.49, per_week: 164.4, per_month: 704.55 },
      ],
      trend_30d: { current: 281, previous: 767, delta_pct: -63.4 },
      weekly: [{ week_start: '2026-11-16', new_words: 45 }],
      monthly: [{ month: '2026-11', new_words: 165 }],
      daily: [
        { date: '2026-11-21', new_words: 0, cumulative: 3913 },
        { date: '2026-11-22', new_words: 9, cumulative: 3922 },
      ],
    },
    retention: {
      all: { reviews: 64771, again: 11457, rate: 82.31 },
      '7d': { reviews: 2817, again: 440, rate: 84.38 },
      '30d': { reviews: 11566, again: 2008, rate: 82.64 },
      '90d': { reviews: 39455, again: 7067, rate: 82.09 },
    },
    behavior: {
      days_studied: 167,
      current_streak: 167,
      longest_streak: 167,
      reviews_per_day: 387.85,
      minutes_per_day: 129.94,
      seconds_per_review: 20.1,
      hours: new Array(24).fill(1),
      weekdays: [1, 2, 3, 4, 5, 6, 7],
    },
    load: {
      due_today: 0,
      overdue_7d: 0,
      learning: 0,
      new_cards: 34784,
      new_vocab_words: 18415,
      new_vocab_cards: 21533,
      future: [{ date: '2026-11-23', n: 258 }],
      future_total: 2171,
    },
    forecast: {
      clear_backlog_days: 1966,
      next_milestone: 4000,
      remaining_to_milestone: 78,
      milestone_eta_days: 9,
      milestone_eta_date: '2026-12-01',
    },
    weak: {
      decks: [{ deck: '素材生词', reviews: 2780, rate: 79.42 }],
      leech_words: [{ word: '八つ', reading: 'やっつ', lapses: 18, deck: '6000', mature: false }],
    },
    grammar: {
      points_total: 632,
      points_studied: 313,
      by_level: [{ level: 'N5', total: 29, studied: 29 }],
    },
    example_cards: { total: 11952, studied: 234 },
    quality: {
      by_model: [{
        model: 'Japanese Vocabulary', notes: 16556, missing_reading: 1, missing_meaning: 1,
        missing_example: 0, missing_audio: 4412, missing_note: 134, missing_jiten: 0,
      }],
    },
  },
}

test('study analysis renders deduped vocabulary, windows and report actions', () => {
  const text = textOf(components.StudyAnalysisResult({ t, value: studyValue }))
  assert.match(text, /study\.vocabHero/)
  assert.match(text, /3,922/)
  assert.match(text, /22,337/)
  assert.match(text, /study\.section\.vocab/)
  assert.match(text, /study\.window\.d30/)
  assert.match(text, /9\.37/)
  assert.match(text, /study\.section\.quality/)
  assert.match(text, /八つ/)
  assert.match(text, /study\.leech/)
})

test('study analysis shows empty and error states', () => {
  const empty = textOf(components.StudyAnalysisResult({ t, value: null }))
  assert.match(empty, /study\.empty/)
  const broken = textOf(components.StudyAnalysisResult({
    t,
    value: { ok: false, output: '读收藏失败' },
  }))
  assert.match(broken, /study\.failed/)
  assert.match(broken, /读收藏失败/)
})

test('study analysis card has refresh and report buttons', () => {
  const text = textOf(components.StudyAnalysisCard({
    t,
    call: () => {},
    busy: '',
    value: studyValue,
    reportValue: null,
  }))
  assert.match(text, /study\.refresh/)
  assert.match(text, /study\.report\.run/)
  assert.match(text, /study\.report\.empty/)
  assert.match(text, /3,922/)
})

test('today-new result renders words, status, plan and audit sections', () => {
  const tree = components.TodayNewResult({ t, value: todayValue })
  const text = textOf(tree)
  assert.match(text, /お客様/)
  assert.match(text, /おきゃくさま/)
  assert.match(text, /result\.dryRun/)
  assert.match(text, /result\.plan\.title/)
  assert.match(text, /result\.sense\.failed/)
  assert.match(text, /修不好/)
  assert.match(text, /已不是新卡/)
  assert.match(text, /result\.skip\.noNotes/)
})

test('today-new result handles a committed run and a failed run', () => {
  const committed = JSON.parse(JSON.stringify(todayValue))
  committed.result.commit = true
  committed.result.dry_run = false
  committed.result.write = { committed: true, verified: true, removed: 46, added: 10, tagged: 10 }
  committed.result.artifacts = { picked_json: 'data/daily_new/x/picked.json', report_md: 'output/daily/x.md' }
  const committedText = textOf(components.TodayNewResult({ t, value: committed }))
  assert.match(committedText, /result\.committed/)
  assert.match(committedText, /picked\.json/)

  const failed = { ok: false, exitCode: 2, error: '没有可选的词', result: { ok: false, error: '没有可选的词', picked: [] } }
  const failedText = textOf(components.TodayNewResult({ t, value: failed }))
  assert.match(failedText, /没有可选的词/)
  assert.match(failedText, /result\.failed/)
})

const seasonValue = {
  ok: true,
  commit: false,
  exitCode: 0,
  result: {
    schema: 1,
    tool: 'season-new',
    source: 'subtitles/Yuru Camp',
    generated_at: '2026-11-13T21:00:00',
    window: { episodes: 12, labels: [] },
    params: {
      jitenMax: 12000, workJitenMin: 12001, workJitenMax: 24000,
      workMinCount: 3, minWords: 550, maxWords: 800,
    },
    meta: {
      common_total: 544, work_total: 29, picked: 573,
      work_jiten_max: 24000, work_min_count: 3,
      relaxed: [{ why: '总数不足 550，作品层出现次数放宽到 >=2', from: 3, to: 2 }],
    },
    counts: { episodes: 12, candidates: 840, common: 544, work: 29, picked: 573, notes: 685 },
    tag: '本季生词::Yuru_Camp',
    picked: [{
      word: '鍋', reading: 'なべ', jiten: 5246, occurrences: 20, episodes: 8,
      layer: 'common', notes: [1], first: { text: 'たき火で沸かすと鍋が' },
    }],
    plan: { old: 0, keep: 0, remove: 0, add: 573 },
    write: { committed: false, verified: null, removed: 0, added: 0, tagged: 0 },
    artifacts: {
      report_md: 'output/daily/season_new_Yuru_Camp.md',
      season_json: 'data/daily_new/season/Yuru_Camp.json',
    },
  },
}

test('season-new result renders layers, counts, relaxed note and artifacts', () => {
  const text = textOf(components.SeasonNewResult({ t, value: seasonValue }))
  assert.match(text, /鍋/)
  assert.match(text, /なべ/)
  assert.match(text, /JAR 5,246/)
  assert.match(text, /card\.seasonNew\.commonLayer/)
  assert.match(text, /放宽到 >=2/)
  assert.match(text, /season_new_Yuru_Camp\.md/)
  assert.match(text, /本季生词::Yuru_Camp/)
  assert.match(text, /result\.dryRun/)
})

test('vocab cover result renders hero metrics, table, oov and screen words', () => {
  const tree = components.CoverResult({ t, value: coverValue })
  const text = textOf(tree)
  assert.match(text, /cover\.understood/)
  assert.match(text, /cover\.row\.core/)
  assert.match(text, /cover\.oov\.title/)
  assert.match(text, /放課後/)
  assert.match(text, /cover\.screen\.title/)
  assert.match(text, /94\.0%/)

  const list = { ok: true, result: [coverValue.result, coverValue.result] }
  assert.ok(textOf(components.CoverResult({ t, value: list })).length > 0)
})

test('report result renders monthly JSON as KPIs, maturity and composition', () => {
  const text = textOf(components.ReportResult({ t, value: reportValue }))
  assert.match(text, /report\.retention/)
  assert.match(text, /82\.3%/)
  assert.match(text, /82\.0%/)
  assert.match(text, /42[,.]377/)
  assert.match(text, /report\.maturity/)
  assert.match(text, /report\.composition/)
  assert.match(text, /report\.raw/)
  assert.match(text, /2026-11-03/)
  assert.match(text, /monthly-2026-11\.json/)
})

test('report result shows the empty and parse-error states', () => {
  const empty = textOf(components.ReportResult({ t, value: { exists: false, report: null } }))
  assert.match(empty, /report\.empty/)

  const broken = textOf(components.ReportResult({
    t,
    value: { exists: true, report: null, parseError: '坏 JSON' },
  }))
  assert.match(broken, /report\.failed/)
  assert.match(broken, /坏 JSON/)
})

test('tab bar and compact status pills render their labels', () => {
  const tabs = textOf(components.TabBar({ t, active: 'study-report', onChange: () => {} }))
  assert.match(tabs, /tabs\.editExample/)
  assert.match(tabs, /tabs\.todayNew/)
  assert.match(tabs, /tabs\.cover/)
  assert.match(tabs, /tabs\.report/)
  assert.match(tabs, /tabs\.cardFix/)
  // 卡片修正 tab 是宽按钮（wide），其余不是。
  const wide = nodesOf(components.TabBar({ t, active: 'study-report', onChange: () => {} }))
    .filter((node) => node.props && typeof node.props.className === 'string' && node.props.className.includes('anki-tab-wide'))
  assert.equal(wide.length, 1)

  const corner = textOf(components.StatusCorner({
    t,
    anki: { online: true, version: 6, decks: 25, noteTypes: 15, media: 100, latencyMs: 874 },
    doctor: { status: 'hint', passed: 6, hints: 8, blocking: 0, summary: '可开工' },
    busy: '',
    updated: '2026-11-03T12:00:00.000Z',
    onAction: () => {},
  }))
  assert.match(corner, /status\.online/)
  assert.match(corner, /status\.hint/)
})

test('panel rehydrates cached tab results after a sidebar remount', () => {
  const cache = components.PANEL_CACHE
  cache.snapshot = {
    anki: { online: true, version: 6, decks: 25, noteTypes: 15, media: 100, latencyMs: 874 },
    doctor: { status: 'hint', passed: 6, hints: 8, blocking: 0, summary: '可开工' },
    monthlyReport: { exists: false, path: 'output/reports/ankir/monthly-2026-11.json' },
    refreshedAt: '2026-11-03T12:00:00.000Z',
  }
  cache.results = { 'today-new': todayValue }
  cache.activeTab = 'today-new'

  const text = textOf(components.AnkiPanel({ t }))
  assert.match(text, /お客様/)
  assert.match(text, /result\.plan\.title/)
})

test('edit-example is rendered as a tab panel, not a standalone card', () => {
  const cache = components.PANEL_CACHE
  cache.snapshot = {
    anki: { online: true, version: 6, decks: 25, noteTypes: 15, media: 100, latencyMs: 874 },
    doctor: { status: 'hint', passed: 6, hints: 8, blocking: 0, summary: '可开工' },
    monthlyReport: { exists: false, path: 'output/reports/ankir/monthly-2026-11.json' },
    refreshedAt: '2026-11-03T12:00:00.000Z',
  }
  cache.results = {}
  cache.reportSnapshot = null
  cache.activeTab = 'edit-example'

  const tree = components.AnkiPanel({ t })
  const nodes = nodesOf(tree)
  const panels = nodes.filter((node) => node.props && node.props.role === 'tabpanel')
  assert.deepEqual(panels.map((node) => node.props.id), [
    'anki-panel-edit-example',
    'anki-panel-today-new',
    'anki-panel-vocab-cover',
    'anki-panel-study-report',
    'anki-panel-card-fix',
  ])

  const editPanel = panels[0]
  assert.equal(editPanel.props.hidden, false)
  assert.equal(panels[1].props.hidden, true)
  assert.match(textOf(editPanel), /card\.editExample\.desc/)
  assert.match(textOf(editPanel), /card\.editExample\.lookup/)
  // The tab label carries the title, so a tabbed card must not repeat the h3.
  assert.equal(nodesOf(editPanel).filter((node) => node.type === 'h3').length, 0)
  // No card outside the tab group any more.
  assert.equal(nodes.filter((node) => node.props && node.props.className === 'anki-solo').length, 0)
})

const wordAudioPlanValue = {
  ok: true,
  phase: 'plan',
  word: 'キャンプ場',
  exitCode: 0,
  candidates: [
    { word: 'キャンプ場', reading: 'きゃんぷじょう', noteId: 1792712150771, wordAudio: null, wordAudioEmpty: true, sentenceAudio: 'ik_drama_x.mp3', sentenceAudioEmpty: false, action: '生成 词TTS' },
    { word: 'キャンプ場', reading: 'きゃんぷじょう', noteId: 1792712150772, wordAudio: 'mine-キャンプ場-fd034fb0.mp3', wordAudioEmpty: false, sentenceAudio: null, sentenceAudioEmpty: true, action: '保留' },
  ],
  output: '',
  note: '2 张候选卡；选一张后点「生成/更新」真写。',
}

const wordAudioApplyValue = {
  ok: true,
  phase: 'apply',
  word: 'キャンプ場',
  commit: true,
  noteIds: ['1792712150771'],
  verified: true,
  output: '回读校验 1 张：Word Audio 1 / Sentence Audio 1 非空\n★ 全部通过',
  note: '已真写：合成 TTS、上传媒体、写 Word Audio 字段并回读。',
}

test('word-audio card renders plan candidates with audio status tags', () => {
  const tree = components.WordAudioCard({
    t,
    call: () => {},
    busy: '',
    result: wordAudioPlanValue,
    tabbed: true,
  })
  const text = textOf(tree)
  assert.match(text, /キャンプ場/)
  assert.match(text, /きゃんぷじょう/)
  assert.match(text, /wordAudio\.empty/)
  assert.match(text, /mine-キャンプ場-fd034fb0\.mp3/)
  assert.match(text, /card\.wordAudio\.apply/)
})

test('word-audio card renders apply result with verified badge', () => {
  const tree = components.WordAudioCard({
    t,
    call: () => {},
    busy: '',
    result: wordAudioApplyValue,
    tabbed: true,
  })
  const text = textOf(tree)
  assert.match(text, /result\.committed/)
  assert.match(text, /noteIds/)
  assert.match(text, /回读校验通过/)
})

test('word-audio card shows empty state when no candidates found', () => {
  const emptyPlan = { ...wordAudioPlanValue, candidates: [], note: '没有匹配到任何卡片。' }
  const tree = components.WordAudioCard({
    t,
    call: () => {},
    busy: '',
    result: emptyPlan,
    tabbed: true,
  })
  const text = textOf(tree)
  assert.match(text, /wordAudio\.none/)
})

const cardFixLookupValue = {
  ok: true,
  noteIds: ['1792712150771', '1792712150772'],
  cards: [
    { noteId: 1792712150771, sentence: '愛すべきお客様に最高の笑顔を', word: 'お客様', source: '第01集', hasAinote: true, hasHtml: false, ainote: '讲解…', html: '' },
    { noteId: 1792712150772, sentence: '屋上で待っている', word: '屋上', source: '第02集', hasAinote: false, hasHtml: true, ainote: '', html: '<ruby>屋上<rt>おくじょう</rt></ruby>' },
  ],
  output: '',
}

const cardFixHtmlValue = {
  ok: true,
  field: 'html',
  commit: true,
  noteIds: ['1792712150771'],
  exitCode: 0,
  verified: true,
  cards: [{ noteId: 1792712150771, sentence: '愛すべきお客様に最高の笑顔を', value: '<ruby>お客様<rt>おきゃくさま</rt></ruby>' }],
  output: 'gen --only html：1 张完成\n★ 全部通过',
  note: '默认真写：cards.py gen --commit 已写入选中字段并回读（另一字段不动）。',
}

const cardFixAinoteValue = {
  ok: true,
  field: 'ainote',
  commit: false,
  noteIds: ['1792712150771'],
  exitCode: 0,
  cards: [{ noteId: 1792712150771, sentence: '愛すべきお客様に最高の笑顔を', value: '① お客様＝客人…' }],
  output: 'gen --only ainote：1 张完成（演练）',
  note: '演练：未写库。',
}

test('field-fix card renders selected candidate, sentence and HTML button', () => {
  const tree = components.FieldFixCard({
    t,
    call: () => {},
    busy: '',
    lookupValue: cardFixLookupValue,
    htmlValue: null,
  })
  const text = textOf(tree)
  assert.match(text, /card\.fix\.lookup/)
  assert.match(text, /card\.fix\.cards/)
  assert.match(text, /愛すべきお客様に最高の笑顔を/)
  assert.match(text, /card\.fix\.has/)
  assert.match(text, /card\.fix\.empty/)
  assert.match(text, /card\.fix\.htmlBtn/)
  // select 存在且默认第 0 张；placeholder 是输入框属性，不在文本里。
  const inputs = nodesOf(tree).filter((node) => node.type === 'input')
  assert.ok(inputs.some((node) => node.props.placeholder === 'card.fix.wordInput'))
  const selects = nodesOf(tree).filter((node) => node.type === 'select')
  assert.equal(selects.length, 1)
  assert.equal(selects[0].props.value, '0')
})

test('field-fix card renders both regenerate buttons together', () => {
  const tree = components.FieldFixCard({
    t,
    call: () => {},
    busy: '',
    lookupValue: cardFixLookupValue,
    htmlValue: null,
    ainoteValue: null,
  })
  const text = textOf(tree)
  assert.match(text, /card\.fix\.htmlBtn/)
  assert.match(text, /card\.fix\.ainoteBtn/)
})

test('field-fix card renders AINote button result with its own value', () => {
  const tree = components.FieldFixCard({
    t,
    call: () => {},
    busy: '',
    lookupValue: cardFixLookupValue,
    htmlValue: null,
    ainoteValue: cardFixAinoteValue,
  })
  const text = textOf(tree)
  assert.match(text, /card\.fix\.ainoteBtn/)
  assert.match(text, /① お客様＝客人…/)
  assert.match(text, /result\.dryRun/)
  assert.match(text, /gen --only ainote/)
})

test('field-fix card shows generated result with per-card value and output details', () => {
  const tree = components.FieldFixCard({
    t,
    call: () => {},
    busy: '',
    lookupValue: cardFixLookupValue,
    htmlValue: cardFixHtmlValue,
  })
  const text = textOf(tree)
  assert.match(text, /card\.fix\.generated/)
  assert.match(text, /<ruby>お客様<rt>/)
  assert.match(text, /1792712150771/)
  assert.match(text, /result\.committed/)
  assert.match(text, /gen --only html/)
  // output 折叠区标题走 locale。
  assert.match(text, /card\.fix\.output/)
})

test('field-fix card shows card.fix.none for an empty lookup', () => {
  const tree = components.FieldFixCard({
    t,
    call: () => {},
    busy: '',
    lookupValue: { ok: true, cards: [], noteIds: [] },
    htmlValue: null,
  })
  assert.match(textOf(tree), /card\.fix\.none/)
})

test('card-fix panel uses one word input, target checkboxes and one regenerate button', () => {
  const tree = components.CardFixCard({
    t,
    call: () => {},
    busy: '',
    results: {},
  })
  assert.equal(tree.props.className, 'anki-card')
  const text = textOf(tree)
  assert.match(text, /card\.fix\.title/)
  assert.match(text, /card\.fix\.desc/)
  assert.match(text, /card\.fix\.audio/)
  assert.match(text, /Sentence HTML/)
  assert.match(text, /AINote/)
  assert.match(text, /card\.fix\.run/)

  const nodes = nodesOf(tree)
  // 共用一个单词输入：只有一个非 checkbox 的 input。
  const textInputs = nodes.filter((node) => node.type === 'input' && node.props.type !== 'checkbox')
  assert.equal(textInputs.length, 1)
  assert.equal(textInputs[0].props.placeholder, 'card.fix.wordInput')
  assert.equal(textInputs[0].props.title, 'card.fix.wordTip')
  // 「获取当前单词」是按钮，不是输入框。
  const currentWordBtn = nodes.find((node) => node.type === 'button' && node.props.title === 'currentWord.tip')
  assert.ok(currentWordBtn)

  // 音频 / HTML / AINote + 真写 都是 checkbox（「覆盖已有音频」只在勾了音频时出现，
  // 三个目标默认都不勾，所以这里至少 4 个）。
  const checks = nodes.filter((node) => node.type === 'input' && node.props.type === 'checkbox')
  assert.ok(checks.length >= 4)

  // mouseover tooltip 挂在输入框、目标 checkbox 和按钮上。
  const titles = nodes
    .filter((node) => node.props && typeof node.props.title === 'string')
    .map((node) => node.props.title)
  assert.ok(titles.includes('card.fix.audioTip'))
  assert.ok(titles.includes('card.fix.htmlTip'))
  assert.ok(titles.includes('card.fix.ainoteTip'))
  assert.ok(titles.includes('card.fix.runTip'))
  assert.ok(titles.includes('card.fix.commitTip'))
})

test('card-fix target checkboxes start unticked so nothing regenerates by default', () => {
  // 用户 2026-11-13 定：音频 / Sentence HTML / AINote 三个目标默认都不勾，
  // 必须先勾要重做的字段，「重新生成」才可用（避免一点就把整张卡重做）。
  const tree = components.CardFixCard({ t, call: () => {}, busy: '', results: {} })
  const nodes = nodesOf(tree)
  const inputByTitle = (title) => nodes.find(
    (node) => node.type === 'input' && node.props && node.props.title === title,
  )
  for (const tip of ['card.fix.audioTip', 'card.fix.htmlTip', 'card.fix.ainoteTip']) {
    const input = inputByTitle(tip)
    assert.ok(input, `${tip} checkbox exists`)
    assert.equal(input.props.checked, false, `${tip} 默认不勾`)
  }
  // 一个目标都没勾 → hasTarget 为 false，按钮禁用（无目标提示只在填了单词后显示）。
  const run = nodes.find((node) => node.type === 'button' && node.props.title === 'card.fix.runTip')
  assert.equal(run.props.disabled, true)
})

test('edit-example card has a get-current-word button next to the word input', () => {
  const tree = components.EditExampleCard({
    t, call: () => {}, busy: '', results: {}, tabbed: true,
  })
  const nodes = nodesOf(tree)
  const wordInput = nodes.find((node) => node.type === 'input' && node.props.placeholder === 'card.editExample.wordInput')
  assert.ok(wordInput, 'word input exists')
  const btn = nodes.find((node) => node.type === 'button' && node.props.title === 'currentWord.tip')
  assert.ok(btn, 'get-current-word button next to the word input')
  assert.match(textOf(btn), /currentWord\.btn/)
  // 默认真写 + 同时重写 AINote + 缺译文用模型翻译，三个勾选都在。
  for (const tip of ['card.editExample.commitTip', 'card.editExample.ainoteTip', 'card.editExample.translateTip']) {
    assert.ok(nodes.find((node) => node.type === 'input' && node.props.title === tip), `${tip} checkbox exists`)
  }
})

test('sentence edit result lists the final sentences and the changed fields', () => {
  const tree = components.SentenceEditResult({
    t,
    value: {
      ok: true,
      commit: true,
      verified: true,
      noteId: 1621392136371,
      result: {
        changed: ['Sentence', 'Sentence HTML'],
        sentences: [
          { index: 1, jp: 'その間に彼は居なくなっていました。', cn: '与此同时，他却消失了。', audio: 'a.mp3', needTts: false, translated: false },
          { index: 2, jp: '救急センターでは、夜間でも急患を受け入れている。', cn: '急救中心夜间也接诊。', audio: 'b.mp3', needTts: true, translated: true },
        ],
        audio: { made: ['b.mp3'] },
        backup: 'data/writeback/x.json',
      },
    },
  })
  const text = textOf(tree)
  assert.match(text, /1621392136371/)
  assert.match(text, /Sentence、Sentence HTML/)
  assert.match(text, /救急センター/)
  assert.match(text, /data\/writeback\/x\.json/)
})

test('sentence edit failure shows the real reason instead of a bare 失败', () => {
  // 2026-11-22 的实际故障：Host 漏传 --note-id → argparse 退出码 2、stdout 没有
  // JSON → 面板只显示「失败 · noteId」，用户根本不知道该改什么。
  const tree = components.SentenceEditResult({
    t,
    value: {
      ok: false,
      commit: true,
      noteId: 1621392074785,
      exitCode: 2,
      result: null,
      output: 'usage: sentence_edit.py apply [-h] --note-id NOTE_ID --spec SPEC\n\n'
        + 'sentence_edit.py apply: error: the following arguments are required: --note-id',
    },
  })
  const text = textOf(tree)
  assert.match(text, /card\.editExample\.failed/)
  assert.match(text, /--note-id/, 'failure detail is rendered')
})

test('sentence audio result lists the regenerated files and the failed ones', () => {
  const tree = components.SentenceAudioResult({
    t,
    value: {
      ok: true,
      commit: true,
      verified: true,
      noteId: 1621392119472,
      result: {
        index: [2],
        sentences: [{
          index: 2,
          jp: 'あらかじめ電話をしておくべきでしたね。',
          audio: 'core6000-1621392119472-sentence-2.mp3',
          existed: true,
          bytes: 20736,
        }],
        audio: { made: ['core6000-1621392119472-sentence-2.mp3'], failed: [] },
      },
    },
  })
  const text = textOf(tree)
  assert.match(text, /1621392119472/)
  assert.match(text, /core6000-1621392119472-sentence-2\.mp3/)
  assert.match(text, /20736 B/)
  assert.match(text, /card\.editExample\.audioVerified/)

  const failed = components.SentenceAudioResult({
    t,
    value: {
      ok: false,
      commit: true,
      noteId: 1,
      exitCode: 1,
      result: {
        error: '有句子配音失败，未写库',
        index: [2],
        sentences: [],
        audio: { made: [], failed: [{ index: 2, audio: 'x.mp3', error: 'EPIPE' }] },
      },
    },
  })
  const failedText = textOf(failed)
  assert.match(failedText, /有句子配音失败/)
  assert.match(failedText, /EPIPE/)
})

test('auto pick appends when there is room and replaces the last sentence when full', () => {
  const cand = { jp: '彼はその間に何かをしていた。', ruby: '<ruby>間<rt>かん</rt></ruby>' }
  const one = [{ jp: 'その間。', cn: '那期间。', ruby: 'old', audio: 'a.mp3' }]
  const appended = components.withAutoSentence(one, cand, 2)
  assert.equal(appended.length, 2)
  assert.deepEqual(appended[1], { jp: cand.jp, cn: '', ruby: cand.ruby, audio: '' })
  assert.equal(appended[0].audio, 'a.mp3', 'untouched sentence keeps its audio')

  const two = one.concat([{ jp: '会社の文。', cn: '公司。', ruby: 'r2', audio: 'b.mp3' }])
  const replaced = components.withAutoSentence(two, cand, 2)
  assert.equal(replaced.length, 2, 'still two sentences (card limit)')
  assert.equal(replaced[0].jp, 'その間。')
  assert.equal(replaced[1].jp, cand.jp, 'last sentence replaced by the auto pick')
  assert.equal(replaced[1].audio, '')

  assert.equal(components.withAutoSentence(one, null, 2), null)
  assert.equal(components.withAutoSentence(one, { jp: '' }, 2), null)
})

test('auto reason codes are translated and lastOutputLine picks the real error line', () => {
  const reason = components.autoReasonText(t, 'no-target 3 / too-similar 1')
  assert.match(reason, /card\.editExample\.autoTarget 3/)
  assert.match(reason, /card\.editExample\.autoSimilar 1/)
  assert.equal(components.autoReasonText(t, ''), '')
  assert.equal(
    components.lastOutputLine('usage: x\n\n  error: --note-id required  \n'),
    'error: --note-id required',
  )
})

test('card-fix panel has a get-current-word button next to the word input', () => {
  const tree = components.CardFixCard({ t, call: () => {}, busy: '', results: {} })
  const nodes = nodesOf(tree)
  const btn = nodes.find((node) => node.type === 'button' && node.props.title === 'currentWord.tip')
  assert.ok(btn, 'get-current-word button next to the fix word input')
  assert.match(textOf(btn), /currentWord\.btn/)
})

test('get-current-word fills the word on success and throws when not in review mode', async () => {
  // 静默失败是用户实际踩到的坑：请求成功但 found=false 时必须报错，不能什么都不发生。
  const click = (value, onWord) => {
    const tree = components.CurrentWordButton({
      t,
      call: () => Promise.resolve(value),
      busy: '',
      scope: 'add-example',
      onWord,
    })
    const btn = nodesOf(tree).find((node) => node.type === 'button' && node.props.title === 'currentWord.tip')
    return btn.props.onClick()
  }

  // 拿到词 → 填进输入框（onWord）。
  let filled = null
  await click({ found: true, word: '遭難' }, (word) => { filled = word })
  assert.equal(filled, '遭難')

  // found=false（不在复习界面）→ onClick 返回的 promise 必须被接住（不弹控制台），
  // 错误文案经 call 进面板错误条；不填框。
  filled = 'STALE'
  await click({ found: false, word: '' }, (word) => { filled = word })
  assert.equal(filled, 'STALE', 'found=false 不该调用 onWord')

  // found=true 但卡上没有 Word 字段 → 不填也不 reject（走 currentWordNote 提示行）。
  filled = 'STALE'
  await click({ found: true, word: '' }, (word) => { filled = word })
  assert.equal(filled, 'STALE', '没有 Word 字段不该调用 onWord')
})

test('card-fix panel renders audio and field generation results', () => {
  const tree = components.CardFixCard({
    t,
    call: () => {},
    busy: '',
    results: {
      'word-audio-apply': wordAudioApplyValue,
      'card-fix-ainote': cardFixAinoteValue,
    },
  })
  const text = textOf(tree)
  assert.match(text, /① お客様＝客人…/)
  assert.match(text, /result\.committed/)
})

test('edit-example card renders the sentence editor once a draft is loaded', () => {
  // 用一次性 useState 队列把组件渲染成「已载入一张两句卡 + 已列 Jisho 候选」的状态，
  // 覆盖 draft != null 的分支（真实浏览器里这些分支只在查询成功后才出现）。
  const lookupValue = {
    ok: true,
    cards: [{
      noteId: 1621392136371,
      word: '間',
      sentence: 'その間に彼は居なくなっていました。',
      deckName: '0-日本语学习::1-核心6000',
      modelName: 'Japanese Vocabulary',
    }],
  }
  const draftValue = {
    noteId: 1621392136371,
    word: '間',
    reading: 'かん',
    max: 2,
    sentences: [
      { jp: 'その間に彼は居なくなっていました。', cn: '与此同时，他却消失了。', ruby: '<ruby>間<rt>かん</rt></ruby>', audio: 'a.mp3' },
      { jp: '会社の長期休業制度を利用して、フランスに1年間留学した。', cn: '', ruby: '', audio: '' },
    ],
  }
  const jishoValue = {
    ok: true,
    max: 2,
    // 自动挑选的结果：面板据此预选中，手选只是可选项。
    autoIndex: 1,
    autoReason: '',
    candidates: [
      { index: 1, jp: '救急センターでは、夜間でも急患を受け入れている。', source: 'Jreibun', len: 24, rubyOk: true, hasTarget: true, en: 'The ER accepts patients at night.' },
      { index: 2, jp: '会議は1時間で終わる予定だった。', source: 'Tatoeba', len: 15, rubyOk: false, hasTarget: true, en: 'The meeting was to end in an hour.' },
    ],
  }
  const queue = ['間', lookupValue, 0, draftValue, jishoValue, 0, '', true, true, true]
  let index = 0
  const original = React.useState
  React.useState = (init) => {
    const value = index < queue.length ? queue[index] : (typeof init === 'function' ? init() : init)
    index += 1
    return [value, () => {}]
  }
  let tree
  try {
    tree = components.EditExampleCard({ t, call: () => Promise.resolve(null), busy: '', results: {}, tabbed: true })
  } finally {
    React.useState = original
  }
  const nodes = nodesOf(tree)
  const textareas = nodes.filter((node) => node.type === 'textarea')
  assert.equal(textareas.length, 2, 'two sentence editors')
  assert.equal(textareas[1].props.value, '会社の長期休業制度を利用して、フランスに1年間留学した。')
  assert.ok(nodes.find((node) => node.type === 'button' && node.props.title === 'card.editExample.up'))
  assert.ok(nodes.find((node) => node.type === 'button' && node.props.title === 'card.editExample.down'))
  assert.ok(nodes.find((node) => node.type === 'button' && node.props.title === 'card.editExample.remove'))
  // 「重新生成例句音频」：每句一个按钮（句子没改也能重配 mp3），不写字段。
  const regen = nodes.filter((node) => node.type === 'button'
    && node.props.title === 'card.editExample.regenAudioTip')
  assert.equal(regen.length, 2, '每句一个「重新生成音频」按钮')
  assert.match(textOf(regen[1]), /card\.editExample\.regenAudio/)
  assert.equal(regen[1].props.disabled, false, '空闲时可点（不受「保存例句」限制）')
  const save = nodes.find((node) => node.type === 'button' && node.props.title === 'card.editExample.saveTip')
  assert.ok(save, 'save button exists')
  assert.equal(save.props.disabled, false)
  const text = textOf(tree)
  assert.match(text, /救急センター/)
  assert.match(text, /card\.editExample\.replace/)
  assert.match(text, /card\.editExample\.append/)
  // 自动选句是默认：有「自动挑一句」按钮，自动挑中的那条带标记、提示里点名第几条。
  assert.ok(nodes.find((node) => node.type === 'button' && node.props.title === 'card.editExample.autoTip'),
    'auto pick button exists')
  assert.match(text, /card\.editExample\.autoBadge/)
  assert.match(text, /card\.editExample\.autoHint/)
  // 译文空着的那句给出提示（保存时会走模型翻译或手填）。
  assert.match(text, /card\.editExample\.pendingCn/)
  // 两句卡：追加按钮被禁用（上限 2）。
  const append = nodes.find((node) => node.type === 'button' && textOf(node) === 'card.editExample.append')
  assert.equal(append.props.disabled, true)
})
