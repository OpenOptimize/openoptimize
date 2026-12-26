// The Porter stemmer (M. F. Porter, "An algorithm for suffix stripping", Program 14(3), 1980),
// with the author's later changes ("abli" as "bli", and "logi"). Written here so that the scorer
// keeps no runtime dependencies. It folds a word's endings: "sharpening" and "sharpened" agree.

const STEP2: [string, string][] = [
  ['ational', 'ate'], ['ization', 'ize'], ['iveness', 'ive'], ['fulness', 'ful'], ['ousness', 'ous'], ['tional', 'tion'],
  ['biliti', 'ble'], ['entli', 'ent'], ['ousli', 'ous'], ['ation', 'ate'], ['alism', 'al'], ['aliti', 'al'], ['iviti', 'ive'],
  ['enci', 'ence'], ['anci', 'ance'], ['izer', 'ize'], ['alli', 'al'], ['ator', 'ate'], ['logi', 'log'], ['bli', 'ble'], ['eli', 'e'],
]
const STEP3: [string, string][] = [
  ['icate', 'ic'], ['ative', ''], ['alize', 'al'], ['iciti', 'ic'], ['ical', 'ic'], ['ness', ''], ['ful', ''],
]
const STEP4 = ['ement', 'ance', 'ence', 'able', 'ible', 'ment', 'ant', 'ent', 'ism', 'ate', 'iti', 'ous', 'ive', 'ize', 'al', 'er', 'ic', 'ou']

/** Whether the letter at `i` is a consonant: "y" is one at the start or after a vowel. */
function consonant(w: string, i: number): boolean {
  let flip = false
  // "y" depends on the letter before it, which may be a "y" too.
  while (i > 0 && w[i] === 'y') {
    flip = !flip
    i--
  }
  const base = w[i] === 'y' || !'aeiou'.includes(w[i]!)
  return flip ? !base : base
}

/** How many times a run of vowels is followed by a run of consonants. */
function measure(w: string): number {
  let m = 0
  let vowel = false
  for (let i = 0; i < w.length; i++) {
    const c = consonant(w, i)
    if (c && vowel) m++
    vowel = !c
  }
  return m
}

const hasVowel = (w: string): boolean => [...w].some((_, i) => !consonant(w, i))
const doubled = (w: string): boolean => w.length > 1 && w[w.length - 1] === w[w.length - 2] && consonant(w, w.length - 1)
/** Ends consonant, vowel, consonant, the last not w, x or y: "hop", "fil". */
const shortEnd = (w: string): boolean => {
  const n = w.length
  return n > 2 && consonant(w, n - 1) && !consonant(w, n - 2) && consonant(w, n - 3) && !'wxy'.includes(w[n - 1]!)
}

function swap(w: string, list: [string, string][]): string {
  for (const [end, to] of list)
    if (w.endsWith(end)) {
      const root = w.slice(0, -end.length)
      return measure(root) > 0 ? root + to : w
    }
  return w
}

export function stemmer(word: string): string {
  let w = word
  // Longer than any English word: a run of letters, not worth the time.
  if (w.length < 3 || w.length > 60) return w

  if (w.endsWith('sses') || w.endsWith('ies')) w = w.slice(0, -2)
  else if (w.endsWith('s') && !w.endsWith('ss')) w = w.slice(0, -1)

  if (w.endsWith('eed')) {
    if (measure(w.slice(0, -3)) > 0) w = w.slice(0, -1)
  } else {
    const cut = w.endsWith('ed') ? 2 : w.endsWith('ing') ? 3 : 0
    if (cut && hasVowel(w.slice(0, -cut))) {
      w = w.slice(0, -cut)
      if (w.endsWith('at') || w.endsWith('bl') || w.endsWith('iz')) w += 'e'
      else if (doubled(w) && !'lsz'.includes(w[w.length - 1]!)) w = w.slice(0, -1)
      else if (measure(w) === 1 && shortEnd(w)) w += 'e'
    }
  }
  if (w.endsWith('y') && hasVowel(w.slice(0, -1))) w = w.slice(0, -1) + 'i'

  w = swap(swap(w, STEP2), STEP3)

  const end = STEP4.find((e) => w.endsWith(e))
  if (end) {
    if (measure(w.slice(0, -end.length)) > 1) w = w.slice(0, -end.length)
  } else if ((w.endsWith('sion') || w.endsWith('tion')) && measure(w.slice(0, -3)) > 1) w = w.slice(0, -3)

  if (w.endsWith('e')) {
    const root = w.slice(0, -1)
    const m = measure(root)
    if (m > 1 || (m === 1 && !shortEnd(root))) w = root
  }
  if (w.endsWith('ll') && measure(w) > 1) w = w.slice(0, -1)
  return w
}
