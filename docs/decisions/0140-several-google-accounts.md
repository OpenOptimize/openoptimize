# 0140: Several Google accounts, and one taking over from another

**Status:** accepted (2026-12-31). Changes [0070](0070-google-connection.md): how many connections there are, what Google is asked for, and what a disconnect tells Google. Changes [0086](0086-search-console-history-is-only-deleted-on-purpose.md): nobody has to pick a property again when its account can't read it any more. The rest of both stands.

## Context

An organization could connect one Google account and a workspace one more. When
the person whose account it was left, every import stopped until someone else
connected. Some sites are also only visible to a client's own account, and
Google Analytics, which comes next, is often kept by different people from
Search Console.

## Decision

- **Any number of accounts at each level, for each product.** Search Console and
  Google Analytics are connected apart, each with its own permission. A
  connection is one account for one product at one level.
- **Google is asked who the account is** (`openid email`). Its lasting ID tells
  accounts apart, so connecting one that is listed renews it, and its address is
  shown. Connections made before this have neither until they are reconnected.
  They go on working. Choosing another account while reconnecting adds that one
  and leaves the first as it was, and the screen says so. Which account an unnamed
  one is can't be asked, so the one chosen takes its place only if it can read
  every property the unnamed one can, or if that one no longer works. Otherwise it
  is added.
- **A property is listed once**, whichever accounts can read it. People choose
  properties, never the account to read one with.
- **A property remembers the account it was last read with** and stays with it.
  When Google withdraws that account's access, someone disconnects it, or it can
  no longer read the property, the import goes on with the next account. The
  workspace's own come first, then the organization's, the longest connected
  first in each. One that works again takes nothing back.
- **Only the loss of access moves a property.** Google not answering, a used-up
  quota, an API that is off and refused install keys are the same for every
  account, or pass. One kind of search being refused doesn't either, as the
  account can still read the property.
- **The import starts again with the new account**, as after a reconnect.
  Finished days are kept, and a day is stored in one go, so it never mixes two
  accounts' answers. Each import tries an account once. With none left it fails
  with the reason the last one gave, and the next automatic import tries them all
  again.
- **An account Google withdrew is tried last, not never.** A changed link key
  marks every connection, and putting the key back makes them work again.
- **Before a disconnect the screen says who takes over**, by asking Google what
  the other accounts can read. If one can't be asked, it says only that it may.
- **Google is told of a disconnect only when nothing else may be using the
  account.** Google's revocation can end everything the account has given the
  project. So the access is only deleted here while another connection on the
  install has the same account, or has one that isn't known. The screen says that
  something else may still use the account, but not where, as that could be
  another organization.

## Consequences

- The migration can only be undone while each level has one account at most.
- People see one more line on Google's screen, for the email address.
- An account connected before this keeps every other disconnect from being told
  to Google until it is reconnected.
- With several accounts, an import that loses one asks Google a few more
  questions before it goes on.
- Google Analytics can be connected through the API already, but no screen offers
  it until its import exists (#514).
