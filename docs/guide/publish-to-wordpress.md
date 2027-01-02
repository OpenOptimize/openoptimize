---
title: Publish to WordPress
description: Connect a WordPress site, send a scored draft to it as a post or page, and update the same post later.
---

Send a draft to your WordPress site without copying and pasting. The text,
images, slug, excerpt and SEO fields go across together, and the first send is
a draft unless you say otherwise.

It needs no plugin in WordPress. Sites hosted on WordPress.com can't be
connected yet.

## Connect a site

An owner or admin does this once.

1. Add the website under **Settings**, in **Sites**, if it isn't there. See
   [Sites](sites.md).
2. Open **Settings → Integrations** and choose **Connect a site**.
3. Enter the address of the site's home page and choose the **Site** it
   belongs to. A name is optional, and helps when a site has a live and a
   staging copy. Choose **Continue**.
4. Choose **Approve in WordPress**. If you are already logged in to WordPress
   as an administrator, log out first. Log in as an **Editor** and choose
   **Yes, I approve of this connection**. WordPress brings you back.

![The Connect a WordPress site dialog, with fields for the WordPress address, the site and an optional name.](./images/publish-connect.webp)

**Approve in WordPress** only shows when OpenOptimize is open over https or at
`127.0.0.1`, as WordPress won't send a password to any other `http://` address,
even `localhost`. If you use `http://localhost:8000`, open
`http://127.0.0.1:8000` instead and sign in again there. If you open it at
another `http://` address, paste a password.

You can also choose **Paste a password instead**, and you are taken straight to
that if **Approve in WordPress** can't be used. In your WordPress profile, find
**Application Passwords** and add one named OpenOptimize. Then enter your
WordPress user name and paste the password in. It is not the password you log
in with.

![WordPress in the Integrations settings with one connected site, showing its site, WordPress user, SEO plugin, who can publish live and who connected it.](./images/publish-settings.webp)

### Use an Editor, not an administrator

An application password can do everything its user can. An administrator can
add users and plugins and change settings, which publishing never needs. An
Editor can write, publish and upload images, and that is enough. If you connect
as an administrator it works, and the page suggests reconnecting as an Editor.

With WordPress's own roles, an Author can publish its own posts but not pages.
A Contributor can only send drafts and posts for review, and can't upload
images.

OpenOptimize keeps the password encrypted and never shows it again, not even to
an owner. To take it back at any time, revoke it in the WordPress profile.

### If it won't connect

| What you see | What to do |
| --- | --- |
| OpenOptimize couldn't find WordPress at that address | Enter the home page's address. If WordPress is in a folder, such as `example.com/blog`, include it. |
| Nothing answered at that address over https | Check the address and that the site is online. If the site has no https, turn it on, usually in the web host's settings. |
| This site's https certificate isn't trusted or has expired | Ask the web host to fix it. The certificate must be current, from a public authority, made for the address you entered and sent with its full chain. |
| This site doesn't use https | Turn on https for the site. A password is never sent without it. |
| This site blocks WordPress's REST API | A security plugin or the web host has turned it off. Ask whoever looks after the site to allow it for signed-in users. |
| Application passwords are switched off on this site | The same: a security plugin or the host has a setting for them. Turn them on. |
| WordPress made the password, then didn't see it | The web host is removing the `Authorization` header. Ask the host to pass it on to WordPress. |
| WordPress didn't accept that user name and application password | Use an application password, not the one you log in with. If both are right, the web host may be removing the `Authorization` header, as above. |
| That WordPress user can't write posts | Connect as an Editor. |
| That address is inside a private network | See [A WordPress inside your network](#a-wordpress-inside-your-network). |

The advice about the REST API and the `Authorization` header is for a web host's
support team. You can send it to them as it is.

## Choose how it is filed

Open the brief and switch the side panel to **Publishing**. The **WordPress**
section holds:

- **Send to**: which connected site it goes to.
- **Type**: a post, a page or another type the site has. It can't change once
  the post is there.
- **Status**: draft, pending review, scheduled, published or private. Once a post
  is published or private this is locked, and a scheduled one can only be moved
  or published now. To take a post down, change it in WordPress.
- **Goes live**, for a scheduled post. It is by the WordPress site's own clock,
  which the panel names, wherever you are.
- **Categories** and **Tags**, looked up on the site. Type a new name to add it
  there. An Editor can add both; an Author can only add tags.

![The WordPress section of Publishing, with Send to, Type, Status, Categories, Tags and an Update an existing post button.](./images/publish-properties.webp)

The featured image, excerpt and social sharing fields are the draft's own, further up the same panel.
The SEO title, meta description and slug are above the draft. See
[Write in the editor](write.md#seo-title-and-meta-description).

## Send it

Choose **Send to WordPress** at the top of the page. The dialog shows what will
be sent and warns you if there is no slug or featured image. Choose
**Send**. It says what it is doing, then links to the post in WordPress.

![The Send to WordPress dialog, listing the type, status, categories, tags, slug, featured image and excerpt before anything is sent.](./images/publish-confirm.webp)

### If the page is already on your site

Before a first send, OpenOptimize looks for the page the draft came from, such as
one you brought in with **Import page** or a page the brief is for. It also looks for any
post or page that has the draft's slug already. If it finds one, you choose:

![The Send to WordPress dialog for a draft that came from a page on the site: the page's title and address, what updating replaces, and the buttons Change in Publishing, Send as a new draft and Update the live page.](./images/publish-existing.webp)

- **Update the live page** (or **Update the post**) replaces its title and text with your
  draft, and its SEO title, meta description and social fields where the draft has them.
  The dialog names what is replaced and says whether WordPress keeps the old text.
  Anything the dialog doesn't list stays as it is. If the address or status would
  change, it says from what to what. A post waiting for review stays that way
  unless you choose a **Status** here.
- **Send as a new draft** leaves that page alone and makes another post.

If only the part after the `?` in the address differs, such as `?lang=fr`, it can be the same page or
another one. Check the page before you choose.

If the WordPress user can't edit the page, you are shown it, but can't update it. If
OpenOptimize couldn't check the site, it says so: choose **Try again**, or **Send as a
new draft** if you know the page isn't there. If it found the page but couldn't read it, it
names the page.

To choose the post yourself, open **Publishing** and choose **Update an existing post**
in the **WordPress** section. Paste its address or type words from its title. **Unlink** undoes
that until you send something. Linking changes nothing in WordPress. The search shows the
titles of private posts and drafts too, where the connected WordPress user can edit them.

If an earlier version made a second post by accident, copy its text into the original page
in WordPress, then move the second one to the Trash. The draft stays tied to the second
post, so to update the original from OpenOptimize, make a new brief and use **Import page**.

The home page can't be found by its address, so look for it by title. A page made with a page
builder may ignore the new text and keep showing the builder's own, so check it after you update.

If the site doesn't answer, OpenOptimize tries three times over about two
minutes. A lost answer never makes a second post: it looks for the first one
before it tries again.

### What goes where

| In OpenOptimize | In WordPress |
| --- | --- |
| The heading at the top of the draft | The post's title |
| The rest of the draft | The post's text, as ordinary blocks you can edit |
| Uploaded images | The media library, with their descriptions and captions |
| Images from other websites | Left where they are, and the dialog says how many |
| Featured image | The featured image, if it is one you uploaded |
| Slug, or the keyword's if it is empty | The address. WordPress adds a number if it is taken, and **Use this** copies that back |
| Excerpt | The excerpt |
| SEO title and meta description | The site's SEO plugin, if it can take them |
| Social title, description and image, where you set them | The same plugin's fields for Facebook or Open Graph |

Images in the media library belong to your site. The published page keeps them
after the brief is deleted here.

If you want the meta description used when the excerpt is empty, choose **Edit**
beside the site in **Settings → Integrations** and select **Copy the meta
description into an empty excerpt**.

### SEO plugins

| Plugin | SEO title, meta description and social fields |
| --- | --- |
| Yoast SEO, All in One SEO, SEOPress | Sent, then read back. You are told if the site didn't keep one. |
| Rank Math | Sent, but it can't confirm them. Check them in WordPress. It doesn't show what is there either, so anything typed there is replaced without asking when the draft has that field filled in. |
| The SEO Framework, another plugin or none | Not sent. WordPress has no place of its own for them. The dialog has a button to copy each text, so you can paste them in. Add a social image by hand. |

A social field you leave blank isn't sent, and the plugin uses its own default.
If you clear one that was sent before, it is cleared in WordPress too. Yoast SEO
takes the social fields only while its **Open Graph data** setting is on. Rank
Math ignores a social image under 200 by 200 pixels.

X can show something else. SEOPress and All in One SEO use their own X settings
until you turn on their option to use the Facebook data for X. Yoast SEO and
Rank Math use these fields for X already.

OpenOptimize works out which plugin the site has when you connect it. If it
guesses wrong, change it under **Edit**.

## Update it later

The button now says **Update in WordPress**. It updates the same post, and never
makes a second one. The first update of a post you linked always asks before it
replaces what is there.

If someone changed the post in WordPress since your last send, nothing is
written, and you choose:

- **Overwrite**, or **Overwrite the live page**, puts your draft over theirs. WordPress keeps the text that was
  there among the post's revisions. The dialog says when WordPress has no old
  version of the post to go back to.
- **Send as a new draft** leaves their post alone and makes another beside it.
  From then on, updates go to the new one. Its address may get a number, as the
  first post has the original. **Status** in Publishing changes to Draft, so
  the next update doesn't put the new one live.
- **Cancel** changes nothing.

![The dialog shown when a post was changed in WordPress, with Cancel, Send as a new draft and Overwrite.](./images/publish-changed.webp)

If the post is in the Trash or was deleted, you can send a new one in its place.
It starts as a draft if it would have gone live, and **Status** in Publishing
then says Draft too.

OpenOptimize never deletes anything in WordPress, takes a post out of the Trash or
takes a live page down. Do those in WordPress. Deleting a brief leaves its post
where it is.

**Publishing history** in Publishing lists the last 50 sends: who, when, how it
went, and what was sent.

## Publish live

Set **Status** in Publishing, then choose **Send to WordPress** or **Update in
WordPress** as usual. The last button says what it will do: **Publish now**,
**Schedule**, **Publish privately**, **Update** or **Update the live page**.

Published, scheduled and private all count as live, and so does changing a post
that already is. Before anything goes live, the dialog names the site, the
address and, for a scheduled post, the time.

What you see is what goes live. If someone else saves the draft after you
opened it, nothing is published until you have looked at their changes.

### Who can publish what

| Who | Drafts and review | Live |
| --- | --- | --- |
| Owners and admins | Yes | Yes |
| Members | Yes | Yes, unless the site is set to **Owners and admins only** |
| Access tokens | Yes | Only if **Access tokens can publish live** is selected, and the person who made the token can |
| Guests, viewers and shared links | No | No |

Both settings are under **Edit** beside the site in **Settings → Integrations**.
The WordPress user has the last word: a Contributor can't publish, whoever
sends.

To send from a script or an AI agent, see
[API, webhooks and agents](api.md#send-a-draft-to-wordpress).

## Reconnect or disconnect

A site shows **Needs reconnecting** when WordPress stops accepting the
password, when the person who connected it leaves the workspace, or when the
server's [encryption key](install.md#the-encryption-key) changes. Nothing is sent until an owner or admin chooses
**Reconnect**. Posts already sent stay matched to their briefs. Revoke the old
password in the WordPress profile afterward, as reconnecting doesn't.

To disconnect a site, choose the trash icon beside it. That deletes OpenOptimize's copy
of the password and changes nothing in WordPress, so revoke the password in the
WordPress profile too. Deleting the site under **Settings → Sites** disconnects
its WordPress as well.

## A WordPress inside your network

OpenOptimize connects only to public addresses over https, so nobody can use it
to reach machines inside your network. If your install and your WordPress are
on the same private network, add this to `.env`:

```bash
OPENOPTIMIZE_PUBLISH_ALLOW_PRIVATE=1
```

Then apply it. A plain restart keeps the old setting:

```bash
docker compose up -d --force-recreate web worker
```

It also lets OpenOptimize use an `http://` address, but WordPress itself turns
application passwords off without https unless it is set up as a `local` site
(`WP_ENVIRONMENT_TYPE`). The setting applies to every workspace on the install. Turn it on only if you trust every owner and admin.

The setting doesn't change how certificates are checked. A self-signed one, or one
from a private authority, is still not accepted, even with `SSL_CERT_FILE` set.

Publishing connects straight to the site. It doesn't use an `HTTPS_PROXY` set on
the server, so the server needs its own way out to the internet.

Next: [Share a draft](share.md).
