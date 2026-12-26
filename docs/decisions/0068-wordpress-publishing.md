# 0068: WordPress publishing

**Status:** accepted (2026-12-22). Builds on the findings of
[0055](0055-wordpress-write-paths.md), the page properties of
[0054](0054-page-properties.md) and the sites of
[0053](0053-sites-scopes-and-markets.md). Seals passwords by the method of
[0044](0044-webhook-secrets-sealed-at-rest.md) and adds rows to the lock order of
[0038](0038-workspace-score-split.md) and [0040](0040-export-and-delete-a-workspace.md).

## Context

A writer finishes a scored draft and copies it into WordPress by hand: the text,
each image, the slug, the excerpt and the SEO fields. Sending it from here means
holding a password for someone's website, writing to a system other people also
edit, and never leaving them with two posts or a lost edit.

## Decision

### What is built

- **WordPress only, in core (MIT).** The names are neutral (`PublishConnection`
  with a `kind`, `Publication`, `PublishAttempt`), and the code that talks to
  WordPress sits behind one small interface: connect, list terms, upload media,
  create or update, read back. There is no general CMS layer until a second CMS is
  being built, since one example is not enough to know its shape.
- **Application passwords only, and no plugin on the WordPress side.** The
  Authorise application screen comes first, pasting a password is the fallback.
  Sites hosted on WordPress.com sign in differently and come later.

### Who can do what

- **Owners and admins connect a site. Owners, admins and members send.** Members
  publish live too, unless the connection limits that to owners and admins.
  Guests, viewers and people on a shared link can't send.
- **API tokens send drafts**, and publish live only where the connection allows it,
  which is off by default.
- **A connection is suspended when the person who connected it loses access**, until
  someone reconnects it, as tokens and webhooks stop (0033).

### Connecting a site

- **Settings → Publishing**, for owners and admins. A connection belongs to a site, and a
  site can have several, such as live and staging.
- **What was found is kept in the person's session** for 30 minutes under a random
  `state`, which the return address carries. Only the browser that started can finish, and
  coming back works once. A pasted password can be corrected without starting again.
- **A site can't send people to another site's approval screen**, and a password that
  comes back is used only at the site that was found. Otherwise a hostile address could
  collect the password of a real site.
- **The password arrives in the return address**, so everything after its `?` is hidden in
  the app's log and the access log. The answer moves the browser to a clean address.
  A reverse proxy in front keeps its own log, which this app can't clean.
- **Requests follow the webhook rules (0033):** https only, every address the name gives
  must be public, the connection goes to a checked address, and no proxy is used.
  `OPENOPTIMIZE_PUBLISH_ALLOW_PRIVATE=1` lifts this for a site inside the network.
  Redirects are followed only while finding the site, each one checked, and never with
  a password.
- **WordPress is asked to return the password to https, or to `127.0.0.1` or `[::1]`.** A
  browser open at one of those two is sent back there, listed as a trusted origin or not,
  as that is where it is signed in. Elsewhere over http the dialog says why it asks for a
  pasted password.
- **A typed `http://` is tried as `https://`**, and finding a site and signing in to it each
  have 30 seconds in all, so a slow site can't hold a web worker.
- **The same host and folder is the same WordPress**, with or without `www.` and however its
  links are written, so a site that changes either can be reconnected and keeps its posts. One
  that moves to another domain is a new connection.
- **Connecting a removed site again brings its row back**, so a brief sent earlier updates
  its post rather than making a second one.
- **An administrator can be connected, with a warning.** Refusing would stop a one-person
  site, where the administrator is the only user.

### What is sent

- **One post per brief and connection**, kept as a `Publication`. It is made when a
  connection is chosen for a brief, not on the first send, so it can say "not sent
  yet" and hold its settings (post type, categories, tags, author, status, date).
- **The slug, featured image and excerpt stay on the draft** (0054) and are not
  repeated on the publication. What was actually sent is on the attempt.
- **The draft's first heading becomes the post title** and leaves the body.
- **The featured image defaults to the draft's first image.**
- **Uploaded images go into the media library**, once each: a map of upload to media
  id, with a hash of the bytes, stops a second copy. Images from other sites are left
  where they are and flagged before sending.
- **The SEO title and meta description go to the site's SEO plugin** where it can take
  them (0055). Otherwise the result offers buttons to copy them. There is no helper
  plugin for now.
- **The meta description is copied into an empty excerpt only where the connection
  says so**, which is off by default.
- **An edit made in WordPress is never overwritten unless someone chooses to.**
  Updating a live post is allowed after a confirmation that names its address.
- **Every send is an attempt**, kept as history: who, when, what exactly was sent and
  what WordPress answered. It never holds a credential.

### How a send runs

- **The worker sends**, as a `publish` job, never a web request. It works through the
  images, then makes the post, then checks what WordPress kept. The rows say what it is
  doing, and the editor asks for them while it does.
- **A press of Send is one attempt.** What is sent is fixed once its images are up and
  written on the attempt before the post is asked for, so a try after a lost answer asks
  for the same thing.
- **Three tries**, 30 and 90 seconds apart, when the site is silent, busy or answers with
  something that isn't WordPress. What WordPress refuses (a permission, a file too big, a
  rejected value) is said at once. A refusal WordPress sends as a 500, such as a file type
  it won't take, is known by its code.
- **A second post is never made because an answer was lost.** The time is written down
  before the post is asked for and cleared only when none was made or the post is
  recorded. A "no" isn't proof: WordPress stores a post before its fields, so only the
  refusals known to come first are taken at their word. While the time stands, any later
  send first looks through that user's 100 newest posts for one made since with the
  same title and slug, and takes that one. If it can't look, or the site has been
  reconnected as someone who can't see that user's posts, it doesn't send. A post retitled in
  WordPress within those minutes wouldn't be found.
- **A post found that way holds the draft as it was then.** If the draft has changed since,
  that is said beside it. Someone may also have edited it in WordPress, so the time it was
  last changed is kept as unknown, nothing is written to it, and an update asks before
  overwriting it.
- **Sends have worker threads of their own** (`WORKER_SEND_THREADS`, 2), so a slow site
  never holds up an import or a brief.
- **An image is found again by its file name**, which ends in part of our own id for it.
- **Every change to the site is made while the job's row is held**, and what came back is
  saved in the same transaction, so two workers can't send the same thing. A request can
  hold that row, and the workspace's shared lock, for as long as the site may take to answer.
- **Access and the connection are checked before every change**, so losing access or
  disconnecting stops a send part way. Images already sent stay in the media library.
- **Once the post exists the send has worked.** What didn't go with it is listed beside it:
  SEO fields are read back, since a 200 proves nothing (0055). Rank Math's can't be, so they are
  reported as sent but not confirmed.
- **A refused password marks the connection** and nothing more is sent there until it is
  reconnected.
- **An empty slug uses the keyword's**, made by the same rules as the editor's offer. The
  two are tested on one table. What WordPress made of it is kept on the publication, and
  the draft's own is left alone.
- **The featured image's alt text goes to the media library**, which is where WordPress
  shows it from. The post's own blocks carry the alt text the draft gives.

### Sending again

- **A later send updates the same post.** It reads the post first and writes only if it holds
  what our last write left there: the text, slug, excerpt, terms, featured image and SEO fields
  (`left`), as well as the modified time. The time alone is in whole seconds, so an edit in the
  same second would be missed.
- **A change of SEO plugin is not an edit.** WordPress stops answering with the fields of one
  that is switched off, so those are not compared, and are remembered in case it comes back.
  A field that is still there and empty was emptied. One the new plugin shows counts as an
  edit, unless it is a copy of what the old one held.
  An update whose answer was lost is taken to have written its SEO fields, so if their plugin
  was already off, the next update after it returns asks, though nobody edited.
- **Anything else is a question, and nothing is written.** Changed in WordPress, in the bin,
  deleted, or live without that having been agreed. The attempt ends with `asked`, the
  question stays on the publication as `asks`, and the answer comes with the next press.
- **A post found after its answer was lost is `unsure`.** Someone may have edited it before it
  was found, and nothing there tells, so its first update asks.
- **Overwriting covers only the version the person was shown.** The answer carries a hash of
  that version, so an edit made after that is asked about again.
- **A new post beside the old one is only for when that was asked.** Beside a changed post it
  starts as a draft. The old one is left as it is, never deleted, never taken out of the bin.
- **An update never takes a post down.** Published and private stay so. A scheduled one can be
  moved or published now, not made a draft again. Nor is a slug WordPress had to change asked
  for again. A status is sent only when it is a new one: said
  again, it could take a post someone is publishing at that moment back to a draft.
- **An empty field is sent only if we filled it in before** (`filled`). Otherwise it may have
  been filled in by hand in WordPress, and is left alone. The same goes for the words of an
  image in the media library, each on its own.
- **WordPress has no "only if unchanged".** The post is read again just before the write, and
  its old versions are counted after it. An edit in the moment between is still written over,
  but it is kept among the post's revisions and the person is told. On a site that keeps no
  revisions it can't be told, and is lost.
- **An update whose answer was lost is not taken for someone's edit** if the post holds what
  was sent, over what was left there before, and has one new version at most. Unsure means
  asking.
- **An update WordPress refused may still be there**, because it stores a post before its terms
  and fields. The post is read back, and one that holds the new text counts as sent.
- **A post with no old version is said to have none**, before anyone overwrites. One never
  updated has none whether or not the site keeps them, and its first update doesn't keep what
  was there, so the post is what is spoken of, not the site.

### Publishing live

- **Live is published, scheduled or private**, and any status a plugin made up. The rule covers
  giving a post one of these and changing a post that has one.
- **Owners and admins always may. Members may unless the connection says admins only**
  (`who_publishes_live`). Guests, viewers and share links can't send at all. A token goes by
  `tokens_publish_live`, off to begin with.
- **The rule is asked when a status is chosen, when Send is pressed and again just before each
  write**, with the status the post has in WordPress at that moment. A role or a setting can
  change while a send waits, and someone can publish a draft there.
- **What the site's own WordPress user can't do is not offered**, from the permissions read when it
  was connected. Reconnecting reads them again.
- **Times are by the site's clock, everywhere.** The box, the confirmation and the pane show what
  WordPress shows, and name the zone. What is sent is the moment itself (`date_gmt`), so nothing
  depends on this server's zone. A time the site's clock skips is refused, and of one that comes
  twice the first is meant.
- **What was on screen is what goes live.** Send says which revision of the draft it showed, and
  is refused if there is a newer one. If the draft is saved again before the worker has read it,
  nothing goes live and the attempt says so: a guest or someone with an editing link may have
  written that. A draft or pending post still goes as it is when it is sent, as no one sees it
  until somebody publishes it.
- **A time that has passed is refused**, because WordPress would publish at once. So is one less
  than a minute away, and no time at all.
- **A scheduled post whose time has come is taken to be live.** WordPress publishes it by itself
  and tells nobody. It is shown as published, and updating it says it changes the live page.
- **Publishing a post with a date to come sends the time now with it.** WordPress would keep it
  scheduled. A draft can have such a date too.
- **The confirmation names the site and the address.** WordPress doesn't tell an Editor how
  addresses are made, but each post says its own pattern, so it is read from this post or the
  newest one there. Another post's pattern has its own category, author or number filled in. If
  any of those may be in the address, or it can't tell, the confirmation says WordPress will
  choose. Overwriting an edit shows the same confirmation when it would also go live.
- **A new post that takes another's place starts as a draft** when it would have gone live: its
  address is not the one that was confirmed. Status is then set to what the new post was made
  with, once it is made, so the next update does not put it live without anyone choosing that.

### Through the API

- **A send is answered at once with its attempt.** The worker does it, so what it finds in
  WordPress comes later, on the attempt and the publication. An edit made there ends it as a
  `conflict`, and the publication lists the choices as bodies to send again with.
- **`overwrite` is the version that was found, not a yes.** A yes would cover edits the caller
  never heard about.
- **Going live has to be said with `live`**, whatever status is chosen, since no one confirms it
  on a screen. Without that, a script that sends drafts would publish once someone picks
  Published in the pane. The worker asks for it again before each write, as a post can turn out
  to be scheduled when a draft was expected.
- **How it is filed can come with the send**, and is kept only if the send is taken. Set apart
  from it, a refused send would leave Published chosen for whoever comes next.
- **A send can name the draft `revision` it is for**, as the screen always does. It is optional,
  since a script may mean whatever is saved.
- **WordPress logins are left out** of answers, errors and webhooks. One can be an email address.
- **A token goes by its maker's role as well as `tokens_publish_live`** (0051). Both are asked
  again before each write, and so is whether the token still works.
- **A webhook tells of each send once**, when it is over and whoever began it, in the
  transaction that ends it. A conflict is told as `publication.failed`: nothing was sent.
- **Connecting a site stays on screen.**

### Choosing where it goes

- **Every choice is in the Properties pane**, and is kept on the publication as it is
  made. The Send dialog only shows it, so nothing can be set there and nowhere else.
- **What was shown is what goes.** The choices are copied when Send is pressed. If someone
  else changed them after the dialog opened, nothing is sent and the person is told.
- **Two people at a time, in each web process, can wait on a site for its lists.** Each holds
  a thread, and a site that hangs must not take them all.
- **The site chosen last is where the pane opens**, then the one tied to the brief's own
  site, then the first by name.
- **Categories and tags are asked of the site each time**, never copied here. A new one is
  made in WordPress when it is added, so what the pane shows is always there. The names
  are kept with the ids, for the pane to show without asking.
- **The type can't change once the post is there**, because WordPress has no way to turn
  a post into a page.
- **A slug WordPress changed is offered, not taken**, and only while the draft's own
  differs from it.
- **A viewer is told the site, the status and the link**, in the pane and in the history.
  Who sent it and what was sent are for the people who can send.

### The password

- **Stored sealed, never readable**, exactly as webhook secrets are (0044): with the
  link key, a key label of its own, and the connection's id sealed inside. A sealed
  password moved to another row, sealed with another key, or swapped for another
  kind of secret reads as unreadable, and the site has to be reconnected.
- **It is set and read through one property**, `PublishConnection.password`, and read
  only where the server signs in to the site, where Settings checks that it still can,
  and where an export takes it out of text people wrote (0040). It is never in an API response, a log, an error, an attempt or
  an export.

### The rows

- **A removed connection keeps its row**, marked `removed`, with its password cleared.
  The history of what was sent, and which post belongs to which brief, still reads
  properly. This is how a webhook is turned off (0033).
- **Deleting a site disconnects its connections**, the same way. Refusing instead would
  make someone find and disconnect each one first, for the same result. The password goes
  however the site is deleted, a shell included, and Postgres refuses a removed
  connection that still has one.
- **Deleting a brief deletes its publications, attempts and image map.** Deleting
  anything here never changes a post in WordPress.
- **Postgres keeps each row in its workspace.** `Publication` has the key 0060 asks
  for on its brief. Every other link between these tables, and from them to a site, a
  page or an upload, has the same kind of key.
- **Exports hold all four tables** without the password: `password_sealed` is on the
  never-written list (0040).
- **Lock order.** A connection comes after the site's rows (site, scopes, markets,
  sources, pages and their rows) and before the brief. Publications, then attempts,
  then the image map come after uploads and before webhooks, because a send ends by
  queueing webhook deliveries.

## Consequences

- Someone with both the database and the link key can read the passwords, so keep the
  key apart from backups. An application password can be revoked in WordPress at any
  time without changing the person's own password.
- If the link key changes, each site has to be reconnected.
- A second CMS can be added as another `kind` without moving any data.
- A site's history outlives its connection, so disconnecting is not a way to erase
  what was sent. Deleting the brief or the workspace is.
