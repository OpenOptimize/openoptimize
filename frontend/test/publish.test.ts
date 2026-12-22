import { describe, expect, it } from 'vitest'
import { endsAs, siteTime, statusesFor, zoneName } from '@/lib/publish'
import type { SendChoice } from '@/lib/types'

const site = (more: Partial<SendChoice> = {}) => ({
  can_go_live: true, post_types: [{ type: 'post', name: 'Posts', taxonomies: [], can_publish: true }], ...more,
}) as SendChoice

describe('a site’s own time', () => {
  it('is said as the site’s clock shows it, wherever this computer is', () => {
    expect(siteTime('2027-01-05T09:00', 'Pacific/Auckland')).toMatch(/^Tuesday,? 5 January 2027 at 9:00.am, Auckland time$/)
    expect(siteTime('2027-07-05T23:30', '-03:30')).toMatch(/5 July 2027 at 11:30.pm, UTC-03:30$/)
  })
  it('names the zone', () => {
    expect(['America/New_York', 'UTC', '+00:00', '+10:00'].map(zoneName)).toEqual(['New York time', 'UTC', 'UTC', 'UTC+10:00'])
  })
})

describe('the statuses offered', () => {
  it('are those that can be had from where the post is', () => {
    expect(statusesFor(site(), 'post', '')).toEqual(['draft', 'pending', 'future', 'publish', 'private'])
    expect(statusesFor(site(), 'post', 'future')).toEqual(['future', 'publish'])
    expect(statusesFor(site(), 'post', 'publish')).toEqual(['publish'])
    expect(statusesFor(site({ can_go_live: false }), 'post', 'draft')).toEqual(['draft', 'pending'])
    expect(statusesFor(site({ can_go_live: false }), 'post', 'future')).toEqual(['future'])
  })
  it('never take a post down', () => {
    expect([endsAs('draft', 'publish'), endsAs('draft', 'future'), endsAs('publish', 'future'), endsAs('private', 'draft')]).toEqual(['publish', 'future', 'publish', 'private'])
  })
})
