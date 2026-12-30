// Words to try writing for a page the draft has no words for: a few from its title or main heading, as
// they would stand in a sentence. By rule alone, so a title it can't read well gives none.
const set = (words: string): Set<string> => new Set(words.split(' '))

const MOST_WORDS = 4

/** Where a long title can be cut. "Of" is not one: "cost of living" is one name. */
const JOINERS = set('and or & + for with without in on at to from into onto by via vs versus using through near about across per as under over between against during inside within')
/** What starts a clause of its own: nothing after it is read. */
const CLAUSES = set('that which who whose when where why while if because before after until than so but how what whether unless')
/** Taken off the front. */
const OPENERS = set('a an the your our my their his her its this these those some')
/** A question, or a sentence of its own, which does not fit in another. */
const SENTENCE = set(
  "i you we they he she it me us them is are am was were be been being do does did don't doesn't didn't can can't cannot could will won't would should shouldn't must may might shall " +
    "have has had haven't hasn't isn't aren't it's that's here's there's what's who's how's let's you're we're they're i'm you'll we'll i've we've there here now not never please gets says wins closes opens launches announces reveals",
)
/** What a title says of itself and not of its subject. */
const ABOUT_ITSELF = set(
  'complete ultimate definitive essential comprehensive beginner beginners simple easy quick full step steps guide guides introduction intro overview tutorial tutorials tip tips trick tricks way ways ' +
    'thing things reason reasons idea ideas example examples mistake mistakes everything anything something need know learn understand understanding best top great good better new free latest update updates ' +
    'faq faqs frequently asked question questions answer answers article post blog page welcome home more read see find get getting started start all part chapter episode lesson checklist explained ' +
    'coming soon hiring request opening hours common important expert professional advice project projects recent quote quotes owners people pros cons do dos donts meet about contact us team help services service privacy policy terms conditions shipping returns add cart checkout view products account login sitemap',
)
/** What says something was done to the subject, at the end: "leaf blowers compared". */
const DONE = set('reviewed compared explained tested ranked rated revealed answered')
/** What finishes a thought: "turn old jeans" says little without "into a bag", "prevent paint" without "from peeling", and "convert word" without "to PDF". */
const FINISHES = set('into onto from to')
/** The first half of a name with a joining word in it: "ride on mowers", "walk in wardrobes", "trade in offers", "ready to wear". */
const BOUND = set('ride carry slip walk built trade sit stand plug clip push pull bolt screw roll drop drive log sign check opt pop fold hook tie stick step build start pick follow lock wash print click add ready free friendly made work all')
/** What joins two of a kind. What follows any other joining word is only about what comes before it. */
const ANDS = set('and or & +')
/** What no phrase cut out of a longer one can end with. */
const UNFINISHED = set('getting going coming making using having taking looking trying keeping doing putting letting get go come make use have take look try keep put let more less most least dos up out off down away better very too every each all any new best top good free own other of the a an your our my their its this these those')
/** What a list is of, when a number starts it: "7 gutter guard myths". Any other number stays, as in "8 ball pool tables". */
const LISTED = set('best top great good easy simple quick ways tips tricks reasons ideas things steps myths mistakes facts signs benefits questions examples types kinds rules secrets hacks lessons problems causes')
/** After one of these the title is about something else: "substitutes for rye flour". */
const INSTEAD = set('substitute substitutes alternative alternatives instead except')
const NUMBERS = set('two three four five six seven eight nine ten eleven twelve fifteen twenty')
/** What a number belongs to even in a list: "three course dinner ideas". */
const COUNTED = set('way factor course axis ball stroke phase hour hours star bedroom bed bathroom door point day days week weeks month months year years minute minutes storey story seater seat wheel piece person people man stage part pack ply burner litre litres liter liters inch inches foot feet metre metres meter meters gram grams kilo kilos tonne tonnes degree degrees mm cm m kg g ml l kw kwh watt watts volt volts percent')

/**
 * Names titles are full of, as they are written. In a title with every word in capitals nothing else tells
 * them from other words, unless the site writes them mid-sentence too. None that is also a common word, such as "Slack" or "May".
 */
const NAMES = new Map(
  (
    'Google Sheets|Google Docs|Google Drive|Google Ads|Google Analytics|Google Maps|Google Business Profile|Search Console|Facebook Ads|Google Workspace|Google Pixel|Microsoft Office|Microsoft Excel|Melbourne Cup|Microsoft Teams|Apple Pay|Apple Watch|New Zealand|New York|New South Wales|' +
    'South Australia|Western Australia|Northern Territory|South Africa|United States|United Kingdom|Hong Kong|Gold Coast|Sunshine Coast|Los Angeles|San Francisco|Bondi Beach|Port Melbourne|North Sydney|Black Friday|Cyber Monday|' +
    'Google|Facebook|Instagram|LinkedIn|YouTube|TikTok|Pinterest|WhatsApp|Reddit|Twitter|Shopify|WordPress|WooCommerce|Webflow|Squarespace|Wix|Magento|Drupal|HubSpot|Mailchimp|Klaviyo|Salesforce|Airtable|Zapier|Xero|MYOB|QuickBooks|' +
    'PayPal|Wi-Fi|Coca-Cola|Amazon|eBay|Etsy|Microsoft|Gmail|ChatGPT|OpenAI|GitHub|GitLab|Docker|Kubernetes|Postgres|PostgreSQL|MySQL|MongoDB|JavaScript|TypeScript|Figma|Canva|Photoshop|iPhone|iPad|Android|' +
    'SEO|API|APIs|CRM|HTML|CSS|URL|URLs|PDF|SaaS|B2B|B2C|GST|DIY|HVAC|USB|HTTPS|SQL|JSON|CSV|' +
    'Bali|Bangkok|Tokyo|Paris|Rome|Dublin|Fiji|Thailand|Vietnam|Indonesia|Mexico|Brazil|Cairns|Townsville|Wollongong|Ballarat|Bendigo|Launceston|Toowoomba|Bondi|Parramatta|Fremantle|' +
    'Australia|Australian|Sydney|Melbourne|Brisbane|Perth|Adelaide|Canberra|Hobart|Darwin|Newcastle|Geelong|Queensland|Victoria|Tasmania|NSW|Auckland|Wellington|London|Manchester|England|Scotland|Ireland|Wales|Britain|British|' +
    'America|American|Canada|Canadian|California|Texas|Florida|Chicago|Boston|Toronto|Vancouver|Singapore|India|Indian|Europe|European|France|French|Germany|German|Italy|Italian|Spain|Spanish|Japan|Japanese|Chinese|Korea|Korean|Asia|Asian|Africa|African|Greek|Greece|' +
    'Christmas|Easter|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|January|February|April|June|July|August|September|October|November|December'
  ).split('|').map((name) => [name.toLowerCase(), name] as const),
)
const LONGEST_NAME = 3

const plain = (word: string): string => word.toLowerCase().replace(/’/g, "'")
/** The words of one part of a title. One with a dash in it is one word. */
const split = (text: string): string[] => text.split(/\s+/).filter(Boolean)
const SMALL = new Set([...JOINERS, ...CLAUSES, ...OPENERS, ...SENTENCE, 'of', 'nor', 'yet', 'up', 'out', 'off', 'down', 'away', 'back'])
// "iPhone" is written so in any title.
const lower = (word: string): boolean => /^\p{Ll}[^\p{Lu}]*$/u.test(word)
const capital = (word: string): boolean => /^\p{Lu}(?:\p{Ll}|['’]\p{L}|$)/u.test(word)
/** Whether only names have capitals here: after the first word, as many words have none as have one, small words aside. */
function inSentenceCase(words: string[]): boolean {
  const rest = words.slice(1).filter((w) => !SMALL.has(plain(w)))
  const small = rest.filter(lower).length
  return small > 0 && small >= rest.filter(capital).length
}

/** A word that is no name in lower case, each side of a hyphen by itself: "Eco-Friendly", "DIY-Friendly" and "T-Shirt". */
const lowered = (word: string): string =>
  word.split('-').map((w, i, all) => (/\p{Lu}/u.test(w.slice(1)) || (i === 0 && all.length > 1 && /^[^\P{Lu}E]$/u.test(w)) ? w : w.toLowerCase())).join('-')

/** Whether a word can end the name of a thing before "and": "kiln drying" or "roof repairs", where "stainless steel" may describe what comes next. */
const ends = (word: string): boolean => /ing$|[^s]s$/.test(word)

/** How often a site writes each word with a capital mid-sentence, less how often without. */
export type Casing = Map<string, number>

/** Reads how a site writes its words from its titles and headings, those with capitals on every word aside. */
export function casingOf(texts: Iterable<string>): Casing {
  const casing: Casing = new Map()
  for (const text of texts) {
    for (const part of text.split(/[:;|–—()[\]?!.,"“”/]+|\s[-·•»]\s/)) {
      const words = split(part)
      if (!inSentenceCase(words)) continue
      for (const [i, w] of words.entries()) {
        if (i === 0) continue
        // Two in a row are one name, and neither is known to be a name alone: "Byron Bay" says nothing of "bay windows".
        const by = capital(w) ? (capital(words[i - 1]!) && i > 1) || capital(words[i + 1] ?? '') ? 0 : 1 : lower(w) ? -1 : 0
        if (by) casing.set(plain(w), (casing.get(plain(w)) ?? 0) + by)
      }
    }
  }
  return casing
}

/** The words as they would stand in the middle of a sentence. `whole` is the part of the title they are from, and `first` where they start in it. */
function inSentence(words: string[], whole: string[], first: number, casing: Casing): string {
  const text = whole.join('')
  const shouted = text === text.toUpperCase()
  const own = !shouted && inSentenceCase(whole)
  const out: string[] = []
  for (let i = 0; i < words.length; ) {
    let length = Math.min(LONGEST_NAME, words.length - i)
    while (length > 0 && !NAMES.has(words.slice(i, i + length).map(plain).join(' '))) length--
    if (length > 0) {
      out.push(NAMES.get(words.slice(i, i + length).map(plain).join(' '))!)
      i += length
      continue
    }
    const word = words[i]!
    const known = NAMES.get(plain(word).replace(/'s$/, ''))
    if (known && /['’]s$/i.test(word)) out.push(known + word.slice(-2).toLowerCase())
    // The "C" of "vitamin C", "C#" and "U shaped".
    else if (!shouted && /^\p{Lu}[#+]*$/u.test(word)) out.push(word)
    else if ((own && first + i > 0) || (casing.get(plain(word)) ?? 0) > 0) out.push(shouted ? word[0] + word.slice(1).toLowerCase() : word)
    // "DIY" and "iPhone" are written so anywhere.
    else out.push(shouted ? word.toLowerCase() : lowered(word))
    i++
  }
  return out.join(' ')
}

/**
 * Two to four words to write for a page, from one part of its title, best first. A part that short is taken
 * whole. A longer one is cut only where a joining word stands, so "Kiln drying and timber grading"
 * gives "kiln drying", and one with nowhere to cut gives none.
 */
export function wordingsIn(part: string, casing: Casing): string[] {
  const whole = split(part)
  const words = whole.map(plain)
  if (words.some((w) => !/^[\p{L}\p{N}][\p{L}\p{N}\p{M}'+#.-]*$|^[&+]$/u.test(w))) return []
  let from = 0
  let to = words.length
  // "How to clean gutters" is about cleaning them.
  if ((words[0] === 'how' || words[0] === 'when' || words[0] === 'where') && words[1] === 'to') from = 2
  else if (words[0] === 'what' && (words[1] === 'is' || words[1] === 'are')) from = 2
  const clause = words.findIndex((w, i) => i >= from && CLAUSES.has(w))
  if (clause >= 0) to = clause
  const countsList = (i: number) => {
    for (let n = i + 1; n < to && !JOINERS.has(words[n]!); n++) if (LISTED.has(words[n]!)) return true
    return false
  }
  const listed = (i: number) => (/^\d+$/.test(words[i]!) || NUMBERS.has(words[i]!)) && i + 1 < to && !COUNTED.has(words[i + 1]!) && countsList(i)
  while (from < to && (OPENERS.has(words[from]!) || listed(from))) from++
  // "Best leaf blowers 2027", "in 2027" and "reviewed and compared".
  while (to > from && (/^(19|20)\d\d$/.test(words[to - 1]!) || JOINERS.has(words[to - 1]!) || DONE.has(words[to - 1]!))) to--
  // "IT support" and "US visa" have no pronoun.
  const shouted = whole.join('') === whole.join('').toUpperCase()
  const pronoun = (i: number) => SENTENCE.has(words[i]!) && (shouted || !/^(IT|US)$/.test(whole[i]!))
  for (let i = from; i < to; i++) if (pronoun(i)) return []
  // "In ground pools" and "made to measure" can't be cut at their joining word, nor "step by step".
  if (JOINERS.has(words[from]!) || words[from] === 'made') return []

  const saysNothing = (w: string) => ABOUT_ITSELF.has(w.replace(/'s?$/, '')) || SMALL.has(w) || /^\d+$/.test(w)
  const read = (start: number, end: number, cut: boolean): string | null => {
    while (start < end && (OPENERS.has(words[start]!) || listed(start))) start++
    const run = words.slice(start, end)
    if (run.length < 2 || run.length > MOST_WORDS || JOINERS.has(run[0]!) || run.every(saysNothing) || run.at(-1) === 'of' || run.includes('about')) return null
    const next = words[end] ?? ''
    if (cut && (UNFINISHED.has(run.at(-1)!) || FINISHES.has(next))) return null
    return inSentence(whole.slice(start, end), whole, start, casing)
  }
  if (clause < 0 && to - from <= MOST_WORDS) {
    const text = read(from, to, false)
    if (text) return [text]
  }

  // Half of "baking without yeast" says the opposite, half of "rye vs wheat" only one side, and half of "step by step" says nothing.
  for (let i = from; i < to; i++) if (/^(without|vs|versus)$/.test(words[i]!) || (JOINERS.has(words[i]!) && (JOINERS.has(words[i + 1]!) || words[i - 1] === words[i + 1]))) return []
  // "How to get your baby to sleep" and "ways to save water in the garden" say half of it when cut.
  if (from === 2 && words[1] === 'to') return []
  const found: string[] = []
  let said = false
  for (let start = from; start < to; ) {
    let end = start
    while (end < to && !JOINERS.has(words[end]!)) end++
    // "Carpet and upholstery cleaning" is one name: a lone word before "and" is half of what follows.
    const paired = end === start + 1 && end < to && ANDS.has(words[end]!)
    if (paired) for (end++; end < to && !JOINERS.has(words[end]!); ) end++
    let first = start
    // "Pros and cons of timber decking" is about the decking.
    const of = words.indexOf('of', start)
    if (of > start && of < end && words.slice(start, of).every(saysNothing)) first = of + 1
    const next = words[end] ?? ''
    if (end < to && !ANDS.has(next) && next !== 'about' && BOUND.has(words[end - 1]!)) break
    // "Stainless steel and glass balustrades" is not about stainless steel.
    if (end < to && ANDS.has(next) && !ends(words[end - 1]!)) break
    // What a guide or tips are for can be the reader: "tips for first home buyers", but not "tips for growing tomatoes".
    if (words[start - 1] === 'for' && !words.slice(start, end).some((w) => w.endsWith('ing'))) break
    if (words[start - 1] === 'to' && end < to && words[start - 2] !== 'guide' && words[start - 2] !== 'introduction') break
    const text = read(first, end, true)
    if (text) found.push(text)
    if (!words.slice(start, end).every(saysNothing)) said = true
    // What comes next is only who or what it is for: "small homes" in "Dog beds for small homes".
    if (words.slice(start, end).some((w) => INSTEAD.has(w)) || (said && !ANDS.has(words[end] ?? ''))) break
    start = end + 1
  }
  return found
}
