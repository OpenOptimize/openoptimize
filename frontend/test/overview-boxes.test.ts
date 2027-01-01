import { describe, expect, it } from 'vitest'
import { arranged, moveBox, same, USUAL } from '../src/lib/overview-boxes'

const names = (boxes: { name: string }[]) => boxes.map((b) => b.name)

describe('the boxes of Overview', () => {
  it('are the usual ones until someone chooses', () => {
    expect(arranged([])).toEqual(USUAL)
    expect(arranged([{ name: 'gone', shown: true }])).toEqual(USUAL)
  })
  it('keep the order chosen, and which are off', () => {
    const own = [...USUAL].reverse().map((b) => ({ ...b, shown: !b.shown }))
    expect(arranged(own)).toEqual(own)
  })
  it('drop one that is gone, and put a new one after the box it usually follows', () => {
    const own = [{ name: 'queries', shown: true }, { name: 'gone', shown: true }, { name: 'losing', shown: true }, { name: 'performance', shown: false }]
    expect(names(arranged(own))).toEqual(['queries', 'gaining', 'losing', 'performance', 'each-figure', 'work'])
    expect(arranged(own).find((b) => b.name === 'performance')!.shown).toBe(false)
  })
  it('move by one, and not past either end', () => {
    expect(names(moveBox(USUAL, 1, -1)).slice(0, 2)).toEqual(['each-figure', 'performance'])
    expect(same(moveBox(USUAL, 0, -1), USUAL)).toBe(true)
    expect(same(moveBox(USUAL, 0, 1), USUAL)).toBe(false)
  })
})
