# 0195: Google is asked about each page in turn, and every change is kept

**Status:** accepted (2026-12-31). Follows [0040](0040-export-and-delete-a-workspace.md), [0071](0071-search-console-figures.md) and
[0082](0082-work-that-comes-round-again.md).

## Context

Search Console shows whether a page is in Google's index today. It keeps no history of a page, and lists at most a thousand for each reason. Its
[URL Inspection API](https://developers.google.com/webmaster-tools/v1/urlInspection.index/inspect) answers for one address at a time, and
[allows](https://developers.google.com/webmaster-tools/limits) 2,000 a day and 600 a minute for each property, and 10 million a day and 15,000 a minute for each Google
project (both pages read in December 2026). A site of 10,000 pages takes days to go through, and several sites can use one property.

## Decision

- **Its own app, `googleindex`.** `sites.indexing` is something else: it reads a site's pages for ourselves.
- **Someone starts it for each site.** It uses up what Google allows the whole property, which other tools may be sharing. Then it comes round every six hours until someone turns
  it off, with the workspace's authority, as automatic imports do.
- **Each page is asked about through the narrowest of the site's properties that has it.** Each property has an allowance of its own, so a folder with one is checked sooner.
  Pages in none of them are counted and said.
- **Pages with clicks in the last 28 days, and pages first seen in the last 30 days that aren't indexed yet, go first.** If a day can't hold everything, every other check is for
  the rest, or a site with many clicked pages would never look at the others. In each group the page asked about longest ago is next. A page Google answered for is not in
  the queue again that day.
- **Every inspection is counted before it is made, tries after a failure too,** in one row for each property that all workspaces share, as Google counts by property whoever asks. It
  holds only a hash of the property's name.
- **At most 1,800 a day are made by themselves,** so 200 are left for a person who wants an answer now. At most 300 a minute: our minute and Google's start at
  different moments, so two of ours can fall in one of Google's. The day is Pacific time, as Google's days are elsewhere. Google doesn't say when this one starts.
- **Sites share a property's day evenly.** One that needs less than its part leaves it to the others. A site that can't check, as it has lost its access, say, is left out until
  it can. Its next turn finds that out from the checks kept back, so sites that take the whole day can't shut it out. Turning a site off and on again doesn't give it a second part. How many pages other workspaces' sites have is read to work this out, and nothing else
  about them. Someone can see that others use the property from how much of its day is used, but not who.
- **Where it had got to isn't written anywhere.** The order comes from when each page was last asked about, and each answer has a transaction of its own, so it goes on from
  wherever it stopped. A job works for five minutes, then goes to the back of the queue, so sites take turns.
- **A change is a change of state, not of crawl.** The verdict, the reason, robots.txt, noindex, how the fetch went, either canonical address, or the verdict on rich results. Each is a
  row with the date it was seen, the first state too. The last answer is kept whole, and earlier ones are not.
- **Indexed means Google's verdict is `PASS`, or its reason starts with "Indexed".** Google has pages in its index with warnings, such as "Indexed, though blocked by robots.txt".
  Any other reason is not indexed, one Google adds later included. No answer is unknown, and so is one that doesn't say. Neither is counted as not indexed.
- **Google is asked in American English,** so its reasons can be told apart. They are kept in its words.
- **How a site stood is written down each day something was checked.** Its list of pages changes, so this couldn't be worked out later. A day with no checks has no row.
- **When Google says its quota is used up, the property waits for every site that uses it:** two minutes, doubled each time in a row, up to four hours. When it
  doesn't answer, that site waits as long. A refused key, a withdrawn grant or no access waits for the next turn and is said on the site.
- **One page Google won't answer for holds up nothing.** It is noted, goes behind the others and is asked about again some hours later, or sooner by a site that asks through another property. Three in a row may be more than
  that. If Google didn't answer at all, we wait. If it refused, which it also does for a page outside a property, a page the property is known to have is asked
  about again: an answer means the pages were refused for themselves, and another refusal that the property was.
- **Owners and admins only,** as everything from Search Console is.
- **It has a worker thread of its own** (`WORKER_INSPECT_THREADS`), so no import or brief waits behind it.
- **Google's answers, changes and daily counts are in the workspace's export,** and go with the workspace. A site that is deleted takes its daily counts. Its pages, and what
  Google said about them, stay as other pages do.

## Consequences

- One worker thread checks one page every second or two, so about 2,000 an hour. An install with many large sites can set more threads.
- A change is dated when it was seen. On a large site that can be days after it happened, and one that came and went between two checks is missed.
- The answer is from Google's index. It isn't a test of the live page.
- Something else using the same property's allowance isn't in our count. Google then says so sooner, and we wait.
- Checking uses the site's connection through the same code as imports, so a change to how Google accounts are chosen reaches it too.
- Only a real account can prove how long an inspection takes, the exact wording of each reason, and when Google's day for this allowance starts.
