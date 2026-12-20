# 0051: Access per workspace, with admin, viewer and guest roles

**Status:** accepted (2026-12-20)

## Context

Access came from the organisation. A login's `Membership` made it an owner or a
member of an organisation, and `workspace_for()` returned that organisation's
first workspace. That held while every install had one organisation with one
workspace, and broke with a second: someone invited to workspace B would land
in A and see everything there, and an owner in one organisation could make a
reset link for a login that also belonged to another.

An agency also needs people with less than full access: clients who read the
briefs written for them, and writers who work on the briefs given to them.
Share links already cover a writer without a login, and stay exactly as they
are (decisions 0031 and 0042).

## Decision

- **Five roles.** Owner and admin are organisation roles, on `Membership.role`.
  Member, viewer and guest are workspace roles, on a new `WorkspaceAccess` row
  that links a membership to one workspace.

  | Role | Reaches | Can |
  | --- | --- | --- |
  | Owner | Every workspace of the organisation | Everything. An organisation can have several. |
  | Admin | Every workspace of the organisation | Everything except giving or taking the owner role, changing, removing, restoring or resetting an owner, and deleting the workspace |
  | Member | The workspaces they have a row for | Every brief: make, change, share, delete, assign guests; see who is in the workspace |
  | Viewer | The workspaces they have a row for | Read every brief and its images. Nothing that changes anything. |
  | Guest | The workspaces they have a row for | Read and write only the briefs assigned to them: the draft, the writer's brief and images |

  A guest can hold rows in several workspaces of one organisation, and belong to
  several organisations. Workspace settings (the score split), access tokens,
  webhooks and exports are an owner's or admin's. Billing does not exist yet;
  when it does, it is an owner's.
- **A guest's writing stops short of the brief itself.** Renaming it, its
  target, its terms and pages, rebuilding it, importing a page and its share
  links change what the brief is or spend money, so they are a member's. This
  matches what a share-link writer can do.
- **Viewers and guests don't see share links or the people list.** A share
  link opens a brief for writing to whoever holds it, so seeing one is a way
  to write. Clients and outside writers don't need the agency's people list.
- **A share link outlives the member who made it.** Links a member made
  keep working after that member is removed or demoted. A link belongs to
  the brief, not the person: the writer holding it is working for the
  workspace, and cutting them off because someone else left would stop work
  nobody chose to stop. Anyone who can still change the brief can revoke it.
- **One function decides.** `accounts/access.py` answers whether a login may
  take an action in a workspace, or on a brief, and lists the briefs it may
  read. Every route, job, export, webhook and public API path asks it. A test
  fails if any other module reads memberships, access rows or assignments,
  except the few that change them (listed in the test with a reason). Another
  calls every signed-in route as someone in the organisation with no access to
  the workspace, and every route that changes something as a viewer, and
  expects each to refuse and change nothing.
- **A brief assignment table** (`BriefAssignment`) says which guests work on
  which brief. Owners, admins and members assign and unassign guests on the
  brief. Assigning someone who is not a guest of that workspace is refused.
- **The current workspace comes from the session.** Signing in, accepting an
  invite and using a reset link store it. Each request checks the login can
  still open it; if not, the session moves to the first workspace the login
  can open, so nobody is ever left in one they have lost. `POST
  /api/session/workspace` moves to another the login can open. Self-hosted
  installs have one workspace and show no switcher; a guest in two
  organisations moves between them from "My briefs".
- **Tokens and webhooks act as their maker can now.** A token reads only the
  briefs its maker can read and changes only what they can change, asked on
  every request: a token whose maker became a viewer reads but changes
  nothing, and one whose maker lost the workspace gets 401. A webhook needs
  its maker to see every brief in the workspace, so it stops for a guest.
  Jobs that build or import ask whether the person who queued them may still
  change the brief.
- **Removing someone suspends their membership** (`Membership.suspended`). They
  lose every workspace of the organisation at once, their name stays on their
  work, their tokens are revoked and their webhooks turned off. If no other
  live membership is left, their login is switched off and every session it
  has ends; their password is kept, so a restore lets them sign in as before.
  An owner or admin restores them, with the role they had, within 90 days
  (`SUSPENDED_DAYS`); only an owner restores an owner. After that the worker's
  housekeeping deletes the membership, its access rows and assignments, and
  the login too unless another organisation or a row of work still names it.
  Anyone can leave an organisation the same way.
- **There is always an owner.** A sole owner can't leave, be demoted or be
  removed while anyone else is in the organisation, and can't leave an
  organisation that has nobody else (deleting the workspace is the way to close
  it). There is no way to delete a login yet; when there is, the same rule
  applies.
- **Invites can go to a login that already exists.** The invite carries any of
  the five roles; only an owner invites an owner. Opening the link says the
  email already has a login and asks the person to sign in as it, then the
  invite adds what it gives to that login. Nobody can accept for a login they
  are not signed in to, and the password is never touched. A new login is made
  as before. Someone already in the workspace can't be invited to it, and
  someone removed is restored rather than invited.
- **Reset links stay in their organisation.** An owner or admin makes one only
  for a login whose memberships, suspended ones included, are all in their
  organisation. Otherwise the screen says only the person can change the
  password, or whoever runs the server can use the `reset_link` command, which
  is unchanged. This is checked again, with the login held, when the link is
  made and when it is used, so a login that joins another organisation in
  between can't be reset through it. Making a link ends only this
  organisation's older unused links.
- **The upgrade changes nobody's access.** The migration gives every member a
  member row for each workspace of their organisation (one, on every install
  so far), and owners stay owners. A test builds a 1.1 database, upgrades it
  and checks each person's role. Going back is refused once anyone is an
  admin, viewer, guest, removed or a member of only some workspaces, since 1.1
  would give them more.
- **Lock order is kept** (decision 0040, rule 1). Changing a role, removing,
  restoring and leaving hold every workspace of the organisation, then its
  memberships, then the login, then access rows and the public API's rows.
  Assigning a guest holds the workspace, the guest's membership, then the
  brief. Accepting an invite holds the workspace, the login's membership
  there, the login, then the invite. The new tables are workspace rows: a
  workspace delete removes them, and the export writes roles into
  `people.json` and assignments into `guests.json`.
- **Access is asked again inside the write.** The first check, before the
  transaction, can be out of date by the time the write runs: a role changed
  or someone removed while the request waited. Every write asks again with the
  workspace and the person's membership held (`access.held_can`), so it lands
  only if they may still make it. The same goes for a token's maker, and for
  the person who asked for an export when the worker builds it.
- **A request names the workspace its tab shows.** The app sends
  `X-Workspace` with every request, reads included. If the session has moved
  to another workspace since (another tab switched, or access ended and it
  fell back), the request is refused with 412: a write doesn't land in a
  workspace nobody was looking at, and a read doesn't put another workspace's
  data in this tab, to be saved back here later. A request naming no
  workspace (an image, an API client) is answered from the session's.
  Not 409, which the editor reads as "your draft is out of date".
- **A tab whose session moved stops.** On the first 412 the tab sends no
  more writes or uploads, and a notice over the page says "You switched to
  [workspace] in another tab. Reload to keep working in [this workspace]",
  with a Reload button that moves the session back and reloads (or just
  reloads, if that workspace is no longer open to them). Writing it had not
  saved is kept in this browser, for that person and brief, with the
  revision it was written over, and offered back when the brief is opened
  again. It is put back only over that same revision; if the brief was saved
  since, it can be copied but not put back, so it never overwrites newer
  work. It is forgotten once saved, when discarded, after a week, or when
  anyone signs out on that browser; two stopped tabs on one brief keep the
  later. An image that was uploading, or answered after the stop, is
  dropped, and the notice says so. Nothing is sent again or reloaded on its own: recovering in
  place (holding saves and uploads to send later) was tried and kept finding
  new ways to lose or overwrite writing.
- **Saves go one at a time.** Each autosave finishes before the next starts,
  so none is sent over a revision another has not taken in. Writing in an
  editor that was closed is sent once, after any save under way, and never
  retried; writing the person agreed to lose on leaving is never sent.
  Someone who changes their own role on People sees the app go by the new
  one at once.
- **One live invite per email in a workspace**, enforced by the database.
  Asking again replaces the old link, except that an admin can't replace an
  owner's invite that has not expired. An invite can't change the role of someone already in the
  workspace: that is done on People.
- **Someone removed is restored from a workspace they had.** The removed list
  shows, and Restore accepts, only people with a role in the workspace in view.
  When the last workspace a removed member had is deleted, there is nowhere
  left to restore them from, so their removal becomes final then, as it would
  after 90 days. They can be invited again like anyone new.
- **Two invites for the same new email, accepted at once, make one login.**
  The second waits for the first, then finds the login it made and asks to
  sign in as it.
- **A reset link made by an admin ends** if the admin loses the right to make
  it (removed or demoted) or the person becomes an owner before it is used.
- **An invite ends with its maker's right to make it.** Accepting checks that
  the person who made it can still invite (and still make owners, for an owner
  invite). Removing someone revokes the invites they made, and lowering their
  role revokes those the new role can't make (all of them for a member,
  viewer or guest; owner invites for an admin), so a later promotion doesn't
  bring them back.
- **A role is where it was given.** Making someone owner or admin, on People
  or by an invite, clears their rows in each workspace, and making an owner or admin a member, viewer or
  guest makes them that in this workspace only, so old rows never come back.
  Someone who stops being a guest here loses the briefs they were given here.
- **Lasting image addresses are for those who can change the brief.** A viewer
  or guest copies images with the in-app address, which ends with their access.
  An upload decides which address to hand back while it holds the person's
  membership, so a role changed meanwhile never turns a stored image into an
  error.
- **Deleting a workspace leaves the others alone.** People who still work in
  another workspace, of this organisation or another, stay signed in, the
  owner who deleted it included, and move to it; only those left with nowhere
  to work, or whose account goes, are signed out.
- **A switched-off login is never taken over.** An invite to the email of a
  login that is switched off, or of any login, is accepted only by signing in
  as it, and the session must still be that login's as it is now.

## Consequences

- A client can be given read-only access, and a writer one brief, without
  either seeing the rest of the agency's work.
- Every new route has to ask `access`; the tests say so if it doesn't.
- An admin is close to an owner. Owners who don't want that give member
  instead.
- Viewers can't yet comment on or approve a brief; that comes with content
  statuses.
