// Turns API answers into what an agent reads: short text plus a compact object.
// The brief's raw `data` is left out on purpose; it is large and the agent
// needs the targets, not the evidence behind them.

import type { AiScoreOut, Brief, BriefList, BriefSummary, Connection, DoneOut, PageProperties, Publication, ScoreOut, SendAttempt, Targets, Weights } from './api.ts'

const TIERS = ['essential', 'important', 'nice', 'longtail']

const market = (b: BriefSummary) => `${b.country}/${b.language}/${b.device}`

const range = (min: number, max: number) => (min === max ? `${min}` : `${min}–${max}`)

// The answers' sources as people know them. One the list does not know is shown as it came.
const ENGINES: Record<string, string> = {
  chat_gpt: 'ChatGPT',
  perplexity: 'Perplexity',
  gemini: 'Gemini',
  claude: 'Claude',
  ai_overview: 'AI Overview',
  ai_mode: 'AI Mode',
}
const engine = (id: string) => ENGINES[id] ?? id

const percent = (part: number) => `${Math.round(part * 100)}%`

const isCustom = (w: Weights | null | undefined): w is Weights =>
  !!w && (Math.round(w.coverage * 100) !== 65 || Math.round(w.usage * 100) !== 10 || Math.round(w.structure * 100) !== 25)

// The workspace chose the split, so it is given as plain numbers with no label; `weights` stays in the result.
const weightsLine = (w: Weights) => `Weights: coverage ${Math.round(w.coverage * 100)}, usage ${Math.round(w.usage * 100)}, structure ${Math.round(w.structure * 100)}.`

export function briefLine(b: BriefSummary): string {
  const score = b.score === null ? '' : `, score ${b.score}`
  const note = b.status === 'failed' && b.error ? ` (${b.error})` : ''
  const done = b.done ? (b.done.edited_since ? ', done (edited since)' : ', done') : ''
  return `- ${b.keyword} [${b.id}]: ${b.status}${note}, ${market(b)}${score}${done}`
}

export function formatBriefList(list: BriefList): string {
  if (list.items.length === 0) return list.total === 0 ? 'No briefs found.' : `No briefs on page ${list.page}.`
  const pages = Math.max(1, Math.ceil(list.total / list.page_size))
  return [`${list.total} brief${list.total === 1 ? '' : 's'}, page ${list.page} of ${pages}:`, ...list.items.map(briefLine)].join('\n')
}

export type BriefDigest = {
  id: string
  keyword: string
  title: string
  status: BriefSummary['status']
  progress: string
  error: string
  country: string
  language: string
  device: string
  score: number | null
  // Marked done by the team when the writing is finished. Never part of the score.
  done: DoneOut | null
  // The split the brief scores with, so an agent can tell a custom one from 65/10/25.
  weights: Weights | null
  also: string[]
  pages: string[]
  found: { url: string; title: string }[]
  related: string[]
  words_guide: Brief['words_guide']
  // Targets someone set for this brief, each with what the ranking pages gave.
  targets: Targets | null
  terms: { id: string; term: string; tier: string; weight: number; min: number; max: number }[]
  questions: string[]
  // What AI answers repeat for the keyword, and the writer's own marks. They count in the AI search score, never in the content score.
  facts: { text: string; engines: string[]; answers: number; ticked: boolean; ignored: boolean }[]
  // Engines that gave no usable answer when the brief was built, so no facts are theirs.
  unanswered_engines: string[]
  // The draft's slug and page properties. Never part of the score.
  slug: string
  properties: PageProperties | null
}

export function digestBrief(b: Brief): BriefDigest {
  return {
    id: b.id,
    keyword: b.keyword,
    title: b.title,
    status: b.status,
    progress: b.progress,
    error: b.error,
    country: b.country,
    language: b.language,
    device: b.device,
    score: b.score,
    done: b.done ?? null,
    weights: b.weights ?? null,
    also: b.also ?? [],
    pages: b.pages ?? [],
    found: (b.found ?? []).map((f) => ({ url: f.url, title: typeof f.title === 'string' ? f.title : '' })),
    related: b.related ?? [],
    words_guide: b.words_guide ?? null,
    targets: b.targets ?? null,
    terms: (b.terms ?? []).map((t) => ({ id: t.id, term: t.term, tier: t.tier, weight: t.weight, min: t.min, max: t.max })),
    questions: b.questions ?? [],
    facts: (b.facts ?? []).map((f) => ({ text: f.text, engines: f.sources.map(engine), answers: f.answers, ticked: f.ticked, ignored: f.ignored ?? false })),
    unanswered_engines: (b.unanswered_engines ?? []).map(engine),
    slug: b.slug ?? '',
    properties: b.properties ?? null,
  }
}

/** Only the targets someone set, beside what they replaced: a score against them is not one against the ranking pages. */
function ownTargets(t: Targets): string[] {
  const pages = (o: { min: number; max?: number | null } | null) =>
    o === null ? 'the ranking pages gave no range' : `ranking pages: ${typeof o.max === 'number' ? range(o.min, o.max) : `${o.min} or more`}`
  const ranges = (['subheadings', 'paragraphs', 'images'] as const).flatMap((id) => {
    const own = t[id]
    return own ? [`Set for this brief: ${range(own.min, own.max)} ${id} (${pages(own.original)})`] : []
  })
  return [...(t.words ? [`Set for this brief: word goal ${t.words.goal} (${pages(t.words.original)}). A guide, never scored.`] : []), ...ranges]
}

export function formatBrief(d: BriefDigest): string {
  const out = [`Brief ${d.id}: "${d.keyword}" (${d.country}/${d.language}/${d.device})`, `Status: ${d.status}${d.progress && d.status !== 'ready' ? ` (${d.progress})` : ''}`]
  if (d.error) out.push(`Error: ${d.error}`)
  if (d.score !== null) out.push(`Draft score: ${d.score}/100${isCustom(d.weights) ? `. ${weightsLine(d.weights)}` : ''}`)
  else if (isCustom(d.weights)) out.push(weightsLine(d.weights))
  if (d.done) out.push(`Marked done by ${d.done.by} on ${d.done.at.slice(0, 10)}${d.done.edited_since ? '. The draft has been edited since' : ''}.`)
  if (d.also.length) out.push(`Also covers: ${d.also.join(', ')}`)
  if (d.properties) out.push(formatProperties(d.slug, d.properties))

  if (d.status === 'choosing') {
    out.push('', 'Waiting for pages to be chosen. Call choose_pages with the URLs to build from.')
    d.found.forEach((f, i) => out.push(`${i + 1}. ${f.url}${f.title ? ` — ${f.title}` : ''}`))
    if (d.related.length) out.push('', `Related searches it could also cover, at one paid search each, with cover_related_searches: ${d.related.join('; ')}`)
  }

  if (d.words_guide) out.push('', `Word count: ${d.words_guide.min}–${d.words_guide.max} (median ${d.words_guide.median})`)
  if (d.targets) out.push(...ownTargets(d.targets))

  if (d.terms.length) {
    out.push('', `Terms (${d.terms.length}), with how many times to use each:`)
    const tiers = [...TIERS, ...new Set(d.terms.map((t) => t.tier).filter((t) => !TIERS.includes(t)))]
    for (const tier of tiers) {
      const terms = d.terms.filter((t) => t.tier === tier)
      if (!terms.length) continue
      out.push(`${tier}: ${terms.map((t) => `${t.term} ${range(t.min, t.max)}`).join('; ')}`)
    }
  }

  if (d.questions.length) {
    out.push('', 'Questions people ask:')
    for (const q of d.questions) out.push(`- ${q}`)
  }

  if (d.facts.length) {
    const ticked = d.facts.filter((f) => f.ticked).length
    out.push('', `What AI answers say (${ticked} of ${d.facts.length} marked as covered by the writer; not part of the content score):`)
    for (const f of d.facts) out.push(`- [${f.ticked ? 'x' : ' '}] ${f.text} (${f.engines.join(', ')}; ${f.answers} ${f.answers === 1 ? 'answer' : 'answers'}${f.ignored && !f.ticked ? '; skipped: not for this draft' : ''})`)
  } else if (d.status === 'ready') {
    // With an engine named below, the brief did ask: it is no old one that rebuilding would fill.
    const why = d.unanswered_engines.length ? '' : ' Briefs built before AI answers were collected have none, nor do ones where no two answers agreed. Rebuilding the brief collects them.'
    out.push('', `What AI answers say: no facts.${why}`)
  }
  const missing = d.unanswered_engines
  // Whatever the status: while it is rebuilding, the last build's facts, or lack of them, still show.
  if (missing.length) {
    const names = missing.length === 1 ? missing[0] : `${missing.slice(0, -1).join(', ')} and ${missing[missing.length - 1]}`
    out.push(`${names} gave no usable answer when this brief was built, so no facts come from ${missing.length === 1 ? 'it' : 'them'}.`)
  }
  return out.join('\n')
}

export function formatScore(s: ScoreOut): string {
  const weightsNote = isCustom(s.weights) ? ` ${weightsLine(s.weights)}` : ''
  const out = [
    `Score ${s.score}/100 (coverage ${percent(s.coverage)}, usage ${percent(s.usage)}, structure ${percent(s.structure)}).${weightsNote} ${s.words} words. Scorer ${s.scorer}.`,
  ]
  const byStatus = (status: string) => s.terms.filter((t) => t.status === status)
  const list = (label: string, status: string) => {
    const terms = byStatus(status)
    if (terms.length) out.push(`${label}: ${terms.map((t) => `${t.term} ${t.count} (aim ${range(t.min, t.max)})`).join('; ')}`)
  }
  out.push('')
  list('Missing', 'missing')
  list('Too few', 'low')
  list('Too many', 'over')
  const ok = byStatus('ok').length
  out.push(`In range: ${ok} of ${s.terms.length} terms`)

  const failed = s.checks.filter((c) => !c.pass)
  if (failed.length) {
    out.push('', 'Checks to fix:')
    for (const c of failed) out.push(`- ${c.label}: ${c.fix}`)
  }
  if (s.actions.length) {
    out.push('', 'Next steps, biggest gain first:')
    for (const a of [...s.actions].sort((x, y) => y.gain - x.gain).slice(0, 10)) out.push(`- ${a.text}${a.detail ? ` (${a.detail})` : ''} +${round(a.gain)}`)
  }
  return out.join('\n')
}

const NO_AI_SCORE = {
  language: 'No AI search score: it reads English only for now.',
  no_facts: 'No AI search score: the brief has no facts from AI answers.',
  few_facts: 'No AI search score: the brief has too few facts from AI answers.',
  unchecked: 'No AI search score yet: someone has to press Check in the app first, because each check costs money.',
}

export function formatAiScore(s: AiScoreOut): string {
  const { coverage, opening, quotable } = s.parts
  const parts = `facts covered ${coverage === null ? 'not checked' : percent(coverage)} of ${s.weights.coverage}, answer up front ${percent(opening)} of ${s.weights.opening}, easier to read and quote ${percent(quotable)} of ${s.weights.quotable}`
  const out = [s.score === null ? `${NO_AI_SCORE[s.why ?? 'unchecked']} Parts: ${parts}.` : `AI search score ${s.score}/100 (${parts}). Separate from the content score.`]
  if (s.ranking_pages) out.push(`The ranking pages average ${s.ranking_pages.score} (${s.ranking_pages.pages} pages).`)
  if (s.out_of_date) out.push('The draft or its brief changed after the last check, so the facts below may be out of date.')
  if (s.warnings.length) {
    out.push('', 'Check these lines, which disagree with what AI answers say:')
    for (const w of s.warnings) out.push(`- "${w.quote}" (AI answers: ${w.fact})`)
  }
  const uncovered = s.points.filter((p) => p.state !== 'covered')
  const todo = uncovered.filter((p) => !p.ignored)
  const ignored = uncovered.filter((p) => p.ignored)
  if (todo.length) {
    out.push('', 'Facts still to cover, in your own words, biggest gain first:')
    for (const p of [...todo].sort((x, y) => y.gain - x.gain)) out.push(`- ${p.text} (${p.answers} ${p.answers === 1 ? 'answer' : 'answers'}${p.state === 'copied' ? '; pasted word for word, so it does not count' : ''}) +${round(p.gain)}`)
  }
  if (ignored.length) {
    out.push('', 'Skipped, so leave these out of the draft. They still count in the score as not covered:')
    for (const p of ignored) out.push(`- ${p.text}`)
  }
  const fixes = s.checks.filter((c) => c.fix)
  if (fixes.length) {
    out.push('', 'Checks to fix:')
    for (const c of fixes) out.push(`- ${c.name}: ${c.fix} +${round(c.gain)}`)
  }
  return out.join('\n')
}

const round = (n: number) => Math.round(n * 10) / 10

/** A draft's page properties as short lines. Never part of the score. */
export function formatProperties(slug: string, p: PageProperties): string {
  const featured = p.featured
  const image = featured.resolved ? `${featured.resolved.url}${featured.resolved.alt ? ` (alt: ${featured.resolved.alt})` : ''}` : 'no image'
  const how = featured.mode === 'first' ? 'first image in the draft' : featured.mode === 'none' ? 'none' : 'chosen upload'
  const social = p.social
  return [
    `Slug: ${slug || '(none yet)'}`,
    `Excerpt: ${p.excerpt || '(none)'}`,
    `Featured image: ${how}, ${image}`,
    ...(social
      ? [
          `Social title: ${social.title || '(none, uses the SEO title)'}`,
          `Social description: ${social.description || '(none, uses the meta description)'}`,
          `Social image: ${social.image.mode === 'chosen' ? `chosen upload, ${social.image.resolved?.url ?? 'no image'}` : 'same as the featured image'}`,
        ]
      : []),
  ].join('\n')
}

export function formatConnections(connections: Connection[]): string {
  if (!connections.length) return 'No WordPress site is connected. An owner or admin can connect one in Settings, under Publishing.'
  return connections
    .map((c) => {
      const live = c.can_publish_live ? 'can publish live' : 'drafts and review only'
      return `- ${c.name} [${c.id}]: ${c.address}, ${c.suspended ? `not usable now. ${c.reason}` : live}. Time zone ${c.time_zone || 'unknown'}.`
    })
    .join('\n')
}

const SEO_NAMES: Record<string, string> = { title: 'SEO title', description: 'meta description', social_title: 'social title', social_description: 'social description', social_image: 'social image' }

function named(fields: unknown): string {
  const names = Array.isArray(fields) ? fields.map((f) => SEO_NAMES[String(f)] ?? String(f)) : []
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : names[0] ?? ''
}

/** What to look over after a post was sent, from the attempt's `left_out`. */
function toCheck(what: Record<string, unknown>): string[] {
  return [
    ...(what.seo_nowhere ? [`The ${named(what.seo)} could not be sent: the site has no SEO plugin that takes them.`] : what.seo ? [`Check the ${named(what.seo)} in WordPress: the site did not confirm it was kept.`] : []),
    ...(what.seo_still ? [`The ${named(what.seo_still)} may still be filled in there.`] : []),
    ...(what.seo_unconfirmed ? ['The SEO fields were sent, but the site can\'t confirm them.'] : []),
    ...(what.featured ? ['The featured image is on another website, so it was not set.'] : []),
    ...(what.raced ? ['Someone changed the post in WordPress at the same moment. Their version is among its revisions.'] : []),
    ...(what.unchecked ? ['The post could not be checked after it was sent, so look it over.'] : []),
  ]
}

const FOUND_BY = {
  source: 'The draft was brought in from',
  near: 'It has the same address as the page the draft was brought in from, except for the part after "?", and may be another page',
  slug: 'It has the slug this draft would ask for',
}

export function formatSend(p: Publication, attempt: SendAttempt): string {
  if (attempt.status === 'sent') {
    const when = p.post?.date ? `, scheduled for ${p.post.date} by the site's clock` : ''
    const what = attempt.left_out
    const said = what.older
      ? 'This draft was NOT sent. An earlier try had reached WordPress after all, and the post is the draft as it was then, without the changes made since. Send again to update it. It is'
      : what.adopted ? 'Nothing was sent this time: an earlier try had already put it in WordPress. Look it over. It is' : 'Sent to WordPress as'
    return [`${said} ${attempt.post_status}${when}: ${attempt.link}`, ...toCheck(attempt.left_out)].join('\n')
  }
  if (attempt.status === 'conflict' && p.conflict) {
    const there = p.conflict.found
    const kept = p.conflict.keeps_versions ? 'WordPress keeps what an overwrite replaces.' : 'Overwriting loses what is there now.'
    const choices = p.conflict.choices.map((c) => `- ${Object.keys(c).length ? JSON.stringify(c) : 'nothing'}${p.conflict!.why === 'unchecked' && !c.as_new ? ', to try the same again' : ''}`)
    const { moves, status_change: turns, replaces = [] } = p.conflict
    return [
      p.conflict.detail,
      ...(there ? [`${FOUND_BY[there.by]}: "${there.title}" (${there.type}, ${there.status}) ${p.conflict.link}`] : []),
      ...(p.conflict.why === 'unchecked' && p.conflict.link ? [p.conflict.link] : []),
      ...(p.conflict.choices.some((c) => c.overwrite) ? [kept] : []),
      ...(replaces.length ? [`Updating it replaces: ${replaces.join(', ')}.`] : []),
      ...(moves ? [`Updating it changes its address from ${moves.was} to ${moves.now}.`] : []),
      ...(turns ? [`Updating it changes its status from ${turns.was} to ${turns.now}.`] : []),
      ...(choices.length ? ['Ask the person which they want. Then call send_to_wordpress again with one of these added:', ...choices] : ['API tokens can\'t change what is live on this site, so someone has to do it on screen.']),
    ].join('\n')
  }
  return `Not sent. ${attempt.error}`
}
