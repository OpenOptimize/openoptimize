// @vitest-environment jsdom
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ScoreChip, scoreChipLabel } from '../src/components/ScoreChip'

describe('the score chip', () => {
  it('reads the score in full, and what it does', () => {
    expect(scoreChipLabel(81)).toBe('Score 81 of 100. Open the brief.')
    expect(scoreChipLabel(0)).toBe('Score 0 of 100. Open the brief.')
    expect(scoreChipLabel(81, true)).toBe('Score 81 of 100. Close the brief.')
  })

  it('says so while the score is not known, rather than reading zero', () => {
    expect(scoreChipLabel(null)).toBe('Score not known yet. Open the brief.')
    const html = renderToStaticMarkup(<ScoreChip score={null} target={70} open={false} onOpen={() => {}} />)
    expect(html).not.toMatch(/>0</)
    // The ring's empty, dashed state.
    expect(html).toContain('stroke-dasharray="2 2"')
  })

  it('shows the number and whether the brief is open', () => {
    const shut = renderToStaticMarkup(<ScoreChip score={81} target={70} open={false} onOpen={() => {}} />)
    expect(shut).toContain('>81<')
    expect(shut).toContain('aria-expanded="false"')
    expect(shut).toContain('aria-label="Score 81 of 100. Open the brief."')
    expect(renderToStaticMarkup(<ScoreChip score={81} target={70} open onOpen={() => {}} />)).toContain('aria-expanded="true"')
  })
})
