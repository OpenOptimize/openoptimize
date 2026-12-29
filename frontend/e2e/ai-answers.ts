// The answers behind the mock brief's facts: some cite ranking pages in the ways engines write
// addresses, one cites something that is not a web page, and one kept nothing but its id.
const LONG = 'https://www.a-very-long-publisher-name-for-a-narrow-panel.example/guides/home-and-garden/how-to-clean-gutters-without-a-ladder-step-by-step'

const answer = (id: string, label: string, text: string, citations: { title?: string; url: string }[] = []) =>
  ({ id, source: id.replace(/-\d+$/, ''), label, text, citations, asked: '2026-12-20T04:00:00Z', cost: 0 })

export const ANSWERS = [
  answer('ai_overview', 'AI Overview', 'Clean gutters twice a year.', [{ title: 'Page 1', url: 'http://site1.example/#:~:text=twice' }]),
  answer('ai_mode', 'AI Mode', 'Rinse with a **hose**.', [{ title: 'Page 1', url: 'https://www.site1.example?utm_source=google' }, { title: 'Again', url: 'https://site1.example/' }]),
  answer('chat_gpt-1', 'ChatGPT', '## Cleaning gutters\n\n- **Scoop** the leaves out by hand.\n- See [this guide](https://site2.example/).', [
    { title: 'Page 2', url: 'https://site2.example/?utm_source=chatgpt.com' },
    { title: '', url: LONG },
    { title: 'Not a page', url: 'javascript:alert(1)' },
  ]),
  answer('chat_gpt-2', 'ChatGPT', 'Start near the downpipe.'),
  answer('chat_gpt-3', 'ChatGPT', 'Use a small trowel to scoop out leaves.'),
  ...[1, 2, 3].map((n) => answer(`gemini-${n}`, 'Gemini', '<b>Scoop</b> leaves out with a trowel.')),
  { id: 'perplexity-1' },
]

/** What each answer behind fact 5 said, one of them put together from a heading and its bullet. The other facts have none, as in a brief built before they were kept. */
export const QUOTES = {
  'chat_gpt-1': { text: 'Scoop the leaves out by hand.', exact: true, under: ['Cleaning gutters'] },
  'chat_gpt-3': { text: 'Use a small trowel to scoop out leaves.', exact: true },
  'gemini-1': { text: '<b>Scoop</b> leaves out with a trowel.', exact: true },
  ai_mode: { text: 'Leaves, tool: by hand or with a small trowel.', exact: false },
}
