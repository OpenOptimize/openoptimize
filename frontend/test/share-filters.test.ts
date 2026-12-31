import { describe, expect, it } from 'vitest'
import { carried } from '../src/components/site/ShareSite.tsx'
import { make, type Item } from '../src/lib/filters.ts'

const all = (...items: Item[]) => ({ join: 'all' as const, items })

describe('the filters a link takes from the screen', () => {
  it('takes plain words in a query or URL', () => {
    expect(carried(all(make('query', 'not_contains', ' acme '), make('address', 'contains', '/blog')))).toEqual({
      only: [{ on: 'query', operator: 'not_contains', value: 'acme' }, { on: 'page', operator: 'contains', value: '/blog' }], left: undefined,
    })
  })
  it('says the ones it can’t keep to', () => {
    const said = carried(all(make('query', 'contains', 'gutter'), make('query', 'not_starts_with', 'acme'), make('device', 'is', 'mobile')))
    expect(said.only).toHaveLength(1)
    expect(said.left).toBe('Query doesn’t start with acme and Device: Mobile')
  })
  it('never turns any of them into all of them', () => {
    const any = { join: 'any' as const, items: [make('query', 'contains', 'gutter'), make('address', 'contains', '/blog')] }
    expect(carried(any)).toEqual({ only: [], left: 'Query contains gutter or URL contains /blog' })
    expect(carried(all(any)).only).toEqual([])
  })
  it('says those past the most a link takes', () => {
    const many = Array.from({ length: 11 }, (_, n) => make('query', 'not_contains', `word ${n}`))
    expect(carried(all(...many))).toMatchObject({ left: 'Query doesn’t contain word 10' })
  })
  it('says what else narrows the list', () => {
    expect(carried(all(make('query', 'contains', 'gutter')), [], ['The search for “acme”'])).toMatchObject({ left: 'The search for “acme”' })
    expect(carried(all(make('device', 'is', 'mobile')), [], ['Position: Top 3']).left).toBe('Device: Mobile; Position: Top 3')
  })
})
