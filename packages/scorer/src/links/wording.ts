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
    "have has had haven't hasn't isn't aren't it's that's here's there's what's who's how's let's you're we're they're i'm you'll we'll i've we've there here not never please",
)
/** What a title says of itself and not of its subject. */
const ABOUT_ITSELF = set(
  'complete ultimate definitive essential comprehensive beginner beginners simple easy quick full step steps guide guides introduction intro overview tutorial tutorials tip tips trick tricks way ways ' +
    'thing things reason reasons idea ideas example examples mistake mistakes everything anything something need know learn understand understanding best top great good better new free latest update updates ' +
    'faq faqs frequently asked question questions answer answers article post blog page welcome home more read see find get getting started start all part chapter episode lesson checklist explained made ' +
    'pros cons do dos donts meet about contact us team work works works help services service',
)
/** What says something was done to the subject, at the end: "leaf blowers compared". */
const DONE = set('reviewed compared explained tested ranked rated revealed answered')
/** What finishes a thought: "turn old jeans" says little without "into a bag". */
const FINISHES = set('into onto')
/** "Water dripping from the ceiling" says little cut before this, where "kiln drying in winter" is fine. */
const FROM = set('from through')
/** What joins two of a kind. What follows any other joining word is only about what comes before it. */
const ANDS = set('and or & +')
/** What no phrase cut out of a longer one can end with. */
const UNFINISHED = set('getting going coming making using having taking looking trying keeping doing putting letting get go come make use have take look try keep put let more less most least better very too every each all any new best top good free own other of the a an your our my their its this these those')
const NUMBERS = set('two three four five six seven eight nine ten eleven twelve fifteen twenty')
/** What a number at the front belongs to: "3 phase power" is no list of three. */
const COUNTED = set('phase hour hours star bedroom bed bathroom door point day days week weeks month months year years minute minutes storey story seater seat wheel piece person people man stage part pack ply burner litre litres liter liters inch inches foot feet metre metres meter meters gram grams kilo kilos tonne tonnes degree degrees mm cm m kg g ml l kw kwh watt watts volt volts percent')

/**
 * Names titles are full of, as they are written. In a title with every word in capitals nothing else tells
 * them from other words, unless the site writes them mid-sentence too. None that is also a common word, such as "Slack" or "May".
 */
const NAMES = new Map(
  (
    'Google Sheets|Google Docs|Google Drive|Google Ads|Google Analytics|Google Maps|Google Business Profile|Search Console|Facebook Ads|Microsoft Excel|Microsoft Teams|Apple Pay|Apple Watch|New Zealand|New York|New South Wales|' +
    'South Australia|Western Australia|Northern Territory|South Africa|United States|United Kingdom|Hong Kong|Gold Coast|Sunshine Coast|Los Angeles|San Francisco|Black Friday|Cyber Monday|' +
    'Google|Facebook|Instagram|LinkedIn|YouTube|TikTok|Pinterest|WhatsApp|Reddit|Twitter|Shopify|WordPress|WooCommerce|Webflow|Squarespace|Wix|Magento|Drupal|HubSpot|Mailchimp|Klaviyo|Salesforce|Airtable|Zapier|Xero|MYOB|QuickBooks|' +
    'Stripe|PayPal|Amazon|eBay|Etsy|Microsoft|Gmail|ChatGPT|OpenAI|GitHub|GitLab|Docker|Kubernetes|Postgres|PostgreSQL|MySQL|MongoDB|JavaScript|TypeScript|Figma|Canva|Photoshop|iPhone|iPad|Android|' +
    'SEO|API|APIs|CRM|HTML|CSS|URL|URLs|PDF|SaaS|B2B|B2C|GST|DIY|LED|HVAC|USB|HTTPS|SQL|JSON|CSV|' +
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
const SMALL = new Set([...JOINERS, ...CLAUSES, ...OPENERS, ...SENTENCE, 'of', 'nor', 'yet'])
const lower = (word: string): boolean => /^\p{Ll}/u.test(word)
const capital = (word: string): boolean => /^\p{Lu}(?:\p{Ll}|['’]\p{L}|$)/u.test(word)
/** Whether only names have capitals here: some other word than a small one has none. */
const inSentenceCase = (words: string[]): boolean => words.slice(1).some((w) => lower(w) && !SMALL.has(plain(w)))

/** How often a site writes each word with a capital mid-sentence, less how often without. */
export type Casing = Map<string, number>

/** Reads how a site writes its words from its titles and headings, those with capitals on every word aside. */
export function casingOf(texts: Iterable<string>): Casing {
  const casing: Casing = new Map()
  for (const text of texts) {
    for (const part of text.split(/[:;|–—()[\]?!.,"“”/]+|\s[-·•»]\s/)) {
      const words = split(part)
      if (!inSentenceCase(words)) continue
      for (const w of words.slice(1)) {
        const by = capital(w) ? 1 : lower(w) ? -1 : 0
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
    // "DIY", "iPhone" and the "C" of "vitamin C" are written so anywhere.
    else if (!shouted && (/\p{Lu}/u.test(word.slice(1)) || (/^\p{Lu}$/u.test(word) && first + i > 0))) out.push(word)
    else if ((own && first + i > 0) || (casing.get(plain(word)) ?? 0) > 0) out.push(shouted ? word[0] + word.slice(1).toLowerCase() : word)
    else out.push(word.toLowerCase())
    i++
  }
  return out.join(' ')
}

/** `aside` when it follows what the title is about: "free delivery" in "Firewood with free delivery". */
export type Wording = { text: string; aside: boolean }

/**
 * Two to four words to write for a page, from one part of its title, best first. A part that short is taken
 * whole. A longer one is cut only where a joining word stands, so "Kiln drying and timber grading"
 * gives "kiln drying", and one with nowhere to cut gives none.
 */
export function wordingsIn(part: string, casing: Casing): Wording[] {
  const whole = split(part)
  const words = whole.map(plain)
  if (words.some((w) => !/^[\p{L}\p{N}][\p{L}\p{N}\p{M}'+#.-]*$|^[&+]$/u.test(w))) return []
  let from = 0
  let to = words.length
  // "How to clean gutters" is about cleaning them.
  if ((words[0] === 'how' || words[0] === 'when' || words[0] === 'where') && words[1] === 'to') from = 2
  else if ((words[0] === 'what' || words[0] === 'who') && (words[1] === 'is' || words[1] === 'are')) from = 2
  const clause = words.findIndex((w, i) => i >= from && CLAUSES.has(w))
  if (clause >= 0) to = clause
  const listed = (i: number) => (/^\d+$/.test(words[i]!) || NUMBERS.has(words[i]!)) && i + 1 < to && !COUNTED.has(words[i + 1]!)
  while (from < to && (OPENERS.has(words[from]!) || listed(from))) from++
  // "Best leaf blowers 2027", "in 2027" and "reviewed and compared".
  while (to > from && (/^(19|20)\d\d$/.test(words[to - 1]!) || JOINERS.has(words[to - 1]!) || DONE.has(words[to - 1]!))) to--
  if (words.slice(from, to).some((w) => SENTENCE.has(w))) return []

  const saysNothing = (w: string) => ABOUT_ITSELF.has(w.replace(/'s?$/, '')) || SMALL.has(w) || /^\d+$/.test(w)
  const read = (start: number, end: number, cut: boolean): string | null => {
    while (start < end && (OPENERS.has(words[start]!) || listed(start))) start++
    const run = words.slice(start, end)
    if (run.length < 2 || run.length > MOST_WORDS || JOINERS.has(run[0]!) || run.every(saysNothing)) return null
    const next = words[end] ?? ''
    if (cut && (UNFINISHED.has(run.at(-1)!) || FINISHES.has(next) || (FROM.has(next) && run.at(-1)!.endsWith('ing')))) return null
    return inSentence(whole.slice(start, end), whole, start, casing)
  }
  if (clause < 0 && to - from <= MOST_WORDS) {
    const text = read(from, to, false)
    if (text) return [{ text, aside: false }]
  }

  const found: Wording[] = []
  let aside = false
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
    const text = read(first, end, true)
    if (text) found.push({ text, aside })
    if (!words.slice(start, end).every(saysNothing)) said = true
    if (said && !ANDS.has(words[end] ?? '')) aside = true
    start = end + 1
  }
  return found
}
