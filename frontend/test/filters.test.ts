import { describe as suite, expect, it } from 'vitest'
import { byFigures, describe, make, NONE, ofChart, read, tooLong, used, write, type Group } from '@/lib/filters'

const guard = make('query', 'contains', 'guard')
const busy = make('clicks', 'at_least', '10')
const list = make('address', 'in', ' /a \n\n/b\n/a')

suite('filters in the address', () => {
  it('reads what it writes, groups and lists too', () => {
    const group: Group = { join: 'any', items: [guard, { join: 'all', items: [busy, list] }] }
    expect(JSON.parse(write(group))).toEqual({ any: [guard, { all: [busy, { on: 'address', operator: 'in', values: ['/a', '/b'] }] }] })
    expect(write(read(write(group)))).toBe(write(group))
  })
  it('opens those from before there were groups', () => {
    expect(read('[{"on":"score","operator":"at_least","value":"0","to":""}]')).toEqual({ join: 'all', items: [make('score', 'at_least', '0')] })
  })
  it('leaves out what it can’t read, and what is half filled in', () => {
    for (const text of [null, '', 'nope', '{}', '7', 'null', '{"or":[]}', '[{"on":"weather"},{"on":"clicks","operator":"contains"},null,[]]', '{"any":{}}']) expect(read(text)).toEqual(expect.objectContaining({ items: [] }))
    expect(write({ join: 'any', items: [make('query'), make('clicks', 'between', '1'), { join: 'all', items: [make('query')] }] })).toBe('')
    expect(write(NONE)).toBe('')
  })
  it('says when a list is too long for an address', () => {
    expect(tooLong(write({ join: 'all', items: [guard] }))).toBe(false)
    expect(tooLong(write({ join: 'all', items: [make('query', 'in', Array.from({ length: 500 }, (_, n) => `query ${n}`).join('\n'))] }))).toBe(true)
  })
})

suite('filters in words', () => {
  it('names each kind', () => {
    const said = [guard, busy, make('ctr', 'between', '1', '5'), list, make('query_is', 'is_not', 'near_me'), make('query', 'matches', '^how')].map((f) => describe(f))
    expect(said).toEqual(['Query contains guard', 'Clicks at least 10', 'CTR % 1 to 5', 'URL is in a list of 2', 'Kind of query isn’t Near me', 'Query matches regex ^how'])
    expect(describe({ join: 'any', items: [guard, make('country', 'is', 'aus')] }, { country: [['aus', 'Australia']] })).toBe('Query contains guard or Country: Australia')
  })
  it('leaves those by a change out without dates to compare', () => {
    const group: Group = { join: 'all', items: [make('clicks_change', 'at_most', '-1'), { join: 'any', items: [make('position_change', 'at_least', '1')] }] }
    expect(used(group, false).items).toEqual([])
    expect(used(group).items).toHaveLength(2)
  })
  it('knows which a chart can’t follow', () => {
    expect([byFigures({ join: 'all', items: [guard] }), byFigures({ join: 'all', items: [guard, { join: 'any', items: [busy] }] })]).toEqual([false, true])
  })
  it('says a chart follows only what the server lets it', () => {
    const either: Group = { join: 'any', items: [busy, guard] }
    expect(ofChart({ join: 'all', items: [busy, guard, either, { join: 'any', items: [guard, list] }] }))
      .toEqual({ join: 'all', items: [guard, { join: 'any', items: [guard, list] }] })
    expect(ofChart(either).items).toEqual([])
    expect(ofChart({ join: 'any', items: [guard, list] }).items).toHaveLength(2)
    // A group that says no more than its parent is no group to the server.
    const both: Group = { join: 'all', items: [guard, busy] }
    expect(ofChart({ join: 'all', items: [both] })).toEqual({ join: 'all', items: [guard] })
    expect(ofChart({ join: 'all', items: [list, both] })).toEqual({ join: 'all', items: [list, guard] })
    expect(ofChart({ join: 'any', items: [both] })).toEqual({ join: 'all', items: [guard] })
  })
})
