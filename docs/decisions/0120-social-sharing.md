# 0120: What a shared link shows

**Status:** accepted (2026-12-31). Refs #437. Adds to [0054](0054-page-properties.md), [0061](0061-properties-pane.md)
and [0119](0119-the-publishing-side.md).

## Context

When a page is shared, sites read its Open Graph title, description and image. Exports filled those from the SEO
title, meta description and featured image, with no way to say something else, and WordPress was sent none.

## Decision

- **Three fields are saved with the draft**: `social_title`, `social_description` and a social image. All are blank
  at first, and a blank one uses the SEO title, meta description or featured image. None is scored.
- **The image is the featured one or one of its own.** There is no "none": the SEO plugins fall back to the featured
  image or the site's default, so it could not be kept. A chosen image is an upload of the brief and follows the
  featured image's rules (0054). Its alt text is the one it has in the draft.
- **They are a section of Publishing, folded until used**, with a preview. The preview cuts the title at about 70
  characters and the description at about 110. Each site cuts at its own length, so it is a guide.
- **Exports carry a field only when it is set**, under the names 0054 kept: `social_title`, `social_description` and
  `social_image`. In HTML the `og:` tags take the social field or else the page's own. A page with an image also gets
  `twitter:card` as `summary_large_image`; X reads the rest from the `og:` tags.
- **WordPress gets them through the site's SEO plugin**, as it does the SEO title (0055). A blank field is never
  written, except to clear one we wrote. A chosen image goes to the media library once. It isn't uploaded when no
  plugin can use it.

  | Plugin | Title and description | Image |
  | --- | --- | --- |
  | Yoast SEO | `_yoast_wpseo_opengraph-title`, `_yoast_wpseo_opengraph-description` | `_yoast_wpseo_opengraph-image` (address) and `_yoast_wpseo_opengraph-image-id` |
  | Rank Math | `rank_math_facebook_title`, `rank_math_facebook_description` | `rank_math_facebook_image` (address) and `rank_math_facebook_image_id`, which is the one it reads |
  | All in One SEO | `og_title`, `og_description` in `aioseo_meta_data` | `og_image_type` as `custom_image`, and `og_image_custom_url` |
  | SEOPress | `_seopress_social_fb_title`, `_seopress_social_fb_desc` | `_seopress_social_fb_img` (address) and `_seopress_social_fb_img_attachment_id` |
  | The SEO Framework | Not sent | Not sent |

  The names were read in each plugin's own source: Yoast SEO 29.2-RC5, Rank Math 1.0.285, All in One SEO 5.0.7,
  SEOPress 10.5.2 and The SEO Framework 5.2.3. The last has the fields but opens none of them to the REST API.
- **The plugins' separate X fields are left alone.** Whether X uses these fields instead is the plugin's own setting.
- **What a site can't take is said** before the send, with buttons to copy the text, and what it didn't keep is said
  after. Yoast takes these fields only while its Open Graph setting is on. Rank Math can't confirm them.
- **Rank Math shows none of its fields**, so what someone typed there can't be seen. A draft with a social field set
  replaces it without asking, as it does the SEO title. A blank one leaves it alone.
- **A post sent before this version has no record of its social fields.** If they were filled in there and the draft
  would write over them, the send asks first. Otherwise they are left alone and don't count as a change, and are
  remembered, so a later send that would write over one asks then. The same goes for the image source All in One SEO
  fills in when a site moves to it from another plugin.
- **An import brings the page's `og:title` and `og:description` only when they differ** from its own title and meta
  description, and into empty fields. Where the page has no title or meta description of its own, the matching one is
  left out, as SEO plugins fill it in by themselves, often with the start of the page. `og:image` is not brought in: a social image has to be the brief's own upload,
  and an import keeps pictures at their own address.

## Consequences

- A canonical address is the one name still reserved for later.
- A plugin that renames a field stops keeping it. The read-back after a send reports that, except for Rank Math.
