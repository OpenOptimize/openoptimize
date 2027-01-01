# 0170: What changed is marked on every chart of a site

**Status:** accepted (2026-12-31, issue #437). Follows [0113](0113-the-search-console-screen.md), [0116](0116-overview.md) and [0040](0040-export-and-delete-a-workspace.md).

## Context

A line going up or down says nothing of why. The reasons are known but kept elsewhere: in someone's head, in a list of sends, on Google's own pages.
Several charts show a site's figures and more are coming, so each can't have its own way of showing them.

## Decision

- **A mark is a kind, a first day, a last day, some words, and the pages it is about or the whole site.** `changes.marks.SOURCES` holds a function for each kind. Adding one puts
  it on every chart, in the Changes list and in its switches. A chart goes inside `<Marked>` and gets them all.
- **The Changes list reads only the page asked for.** Each kind is counted in the database and gives its newest few, and those are put in order together (`changes.marks.part`). Sends and Google's updates are read whole, as whether readers saw a send is told by the ones around it, but only those listed are looked up further.
- **A note is stored. A send is not stored a second time.** Sends are read from the publishing record each time, so those from before this exist too, and marking one can never make
  a send fail. A send counts when WordPress has it live: a draft, a send that failed, a scheduled post before its time or one sent again before then, and a send to an address outside the site
  are left out. Deleting a brief takes its sends off the charts, as it takes them from the publishing record.
- **The publishing record keeps three things more for this.** What the post was before an update tells "Published" from "Updated", even for a post someone put live by hand. For a
  scheduled post, when it goes live and the address it will have: WordPress links to one only by its number (`/?p=14`), which is no page's address. Older sends go by the time that was asked
  for and the link WordPress has given since, and may miss one where neither is known.
- **People who only read are told a page went live and when, not who sent it or its score.** A brief's own history tells them no more.
- **A note is about addresses, not page rows.** A page that moves takes its notes with it, and undoing the move gives them back. A note on a page the site no longer lists stays, under its address.
- **Days are Google's.** Its figures for a day are for that day in California, so a send at 9 am in Sydney is marked on the day before there. A mark placed by the reader's own
  clock would sit beside the wrong figures. "Today" for a new note is that day too. People choose the days of a note and can change them.
- **Everyone who sees every brief sees them, and guests don't.** They hold no figures, but they name pages and briefs a guest wasn't given. Whoever can change a brief can add a note, and can change
  or delete anyone's: it is the site's record, not a person's. A note keeps the name of who wrote it.
- **A page's chart shows what is about that page and what is about the whole site.** A site's chart shows everything.
- **All kinds show at first, small and at the foot of the chart.** Each has a shape, so none depends on color. The browser remembers which are turned off, for every site. It is a way of
  looking, not a setting others share.
- **Marks come after the chart.** If they don't load, the chart is as it was and the menu says so.

## Consequences

- The Changes list works out every mark of a site and then cuts a page from it. The most there could be is the number of sends and notes, which is thousands and not millions.
- On a long chart several marks of one kind can fall on the same few pixels. They share one shape, and the tooltip lists each.
- A send made by another tool, or by hand in WordPress, isn't known. That is what notes are for.
- A mark is beside a change in the figures. It doesn't say it caused one.
