# DataForSEO response fixtures

The fixtures in this folder are responses in the shape DataForSEO documents
for its LLM responses, LLM scraper (ChatGPT's website), AI Mode and Google organic endpoints. Their answer text
was written for these tests: none of it was recorded, and no request was made
to make them. The real, recorded responses are the ones under `live/`, below. Field names follow docs.dataforseo.com (v3).

## live/

Real responses, recorded on 19 December 2026 for the public keyword "how to
clean gutters" (Australia), one per engine with web search asked for, and one
from AI Mode. Each is the task as DataForSEO returned it, less its task ID.
They hold the engines' own answers and the pages they cited, and nothing
about the account that asked. What each cost is in its `cost` field: US$0.0655
for the five. `chat_gpt.json` is from when ChatGPT was asked through its API, and is
read here as an API answer.
