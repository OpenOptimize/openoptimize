"""A small WordPress that remembers what it is sent, for tests of sending. It answers as decision
0055 found a real one does, and can refuse, stay silent, or do the work and lose the answer."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from typing import Any

import httpx
from django.db import connection

SITE = "https://wp.example.test"
ROOT = f"{SITE}/wp-json/"
START = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)


def elsewhere(work: Callable) -> Any:
    """Something else happening at the same time, such as someone disconnecting the site: on a
    thread and a database connection of its own, as it would be."""

    def run():
        try:
            return work()
        finally:
            connection.close()

    with ThreadPoolExecutor(1) as pool:
        return pool.submit(run).result(timeout=20)


AIOSEO = {
    "title": None,
    "description": None,
    "og_title": None,
    "og_description": None,
    "og_image_type": "default",
    "og_image_custom_url": None,
}
# The meta each plugin adds to every post, as it answers for one with nothing filled in.
SEO_META = {
    "yoast": {
        "_yoast_wpseo_title": "",
        "_yoast_wpseo_metadesc": "",
        "_yoast_wpseo_opengraph-title": "",
        "_yoast_wpseo_opengraph-description": "",
        "_yoast_wpseo_opengraph-image": "",
        "_yoast_wpseo_opengraph-image-id": "",
    },
    "seopress": {
        "_seopress_titles_title": "",
        "_seopress_titles_desc": "",
        "_seopress_social_fb_title": "",
        "_seopress_social_fb_desc": "",
        "_seopress_social_fb_img": "",
        "_seopress_social_fb_img_attachment_id": 0,
    },
}


class FakeWordPress:
    def __init__(self) -> None:
        self.posts: list[dict] = []
        self.media: list[dict] = []
        self.terms = {"categories": {1: "Uncategorised", 3: "Gutters"}, "tags": {7: "Leaves"}}
        self.requests: list[httpx.Request] = []
        self.now = START
        # Which plugin's fields it keeps: "yoast", "seopress", "aioseo", "rank_math" or none.
        self.seo = "yoast"
        self.rank_math: dict[int, dict] = {}
        self.contributor = False
        # Whether its user may edit what others wrote. If not, they are given only what is public.
        self.edits_others = True
        # An Author has nothing to do with pages: WordPress leaves the type out of what it tells them,
        # and won't list any by status.
        self.author = False
        # Its types beside posts and pages: the name of each, and what WordPress says of it.
        self.types: dict[str, dict] = {}
        # Where the site's pages are, when WordPress is in a folder of its own.
        self.home = SITE
        self.keeps_versions = True
        # How it makes addresses, for the pattern it gives with a post.
        self.address = f"{SITE}/{{y}}/{{m}}/%postname%/"
        self._next = 40
        self._faults: list[tuple[str, str, Any, bool, str]] = []

    # --- going wrong ------------------------------------------------------------------------

    def fails(
        self, method: str, path: str, answer: Any, *, times: int = 1, after: bool = False, asking: str = ""
    ) -> None:
        """The next requests that match get this answer or error. With `after`, the work is done
        first and only its answer is lost. `asking` is something the query has to hold."""
        self._faults += [(method, path, answer, after, asking)] * times

    def calls(self, method: str, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == method and re.search(path, self.path(r))]

    @staticmethod
    def path(request: httpx.Request) -> str:
        return request.url.path.removeprefix("/wp-json/")

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.now += timedelta(seconds=1)
        assert request.headers["authorization"].startswith("Basic ")
        fault = next(
            (
                f
                for f in self._faults
                if f[0] == request.method
                and re.fullmatch(f[1], self.path(request))
                and f[4] in str(request.url.query)
            ),
            None,
        )
        if fault is not None:
            self._faults.remove(fault)
            if fault[3]:
                self._answer(request)
            if isinstance(fault[2], Exception):
                raise fault[2]
            if callable(fault[2]):
                return self._sent(elsewhere(fault[2]))
            return self._sent(fault[2])
        return self._sent(self._answer(request))

    def _sent(self, response: httpx.Response) -> httpx.Response:
        headers = {**response.headers, "date": format_datetime(self.now, usegmt=True)}
        return httpx.Response(
            response.status_code, headers=headers, stream=httpx.ByteStream(response.content)
        )

    # --- answering --------------------------------------------------------------------------

    def _answer(self, request: httpx.Request) -> httpx.Response:
        path, query = self.path(request), request.url.params

        def body() -> dict:
            return json.loads(request.content)

        routes: list[tuple[str, str, Callable]] = [
            ("GET", r"", lambda: {"url": SITE, "home": self.home}),
            ("GET", r"wp/v2/types", lambda: self._types(query)),
            ("GET", r"wp/v2/users/me", lambda: {"id": 2}),
            ("GET", r"wp/v2/(categories|tags)", lambda kind: self._terms(kind, query)),
            (
                "POST",
                r"wp/v2/(categories|tags)",
                lambda kind: self._add_term(kind, body()),
            ),
            ("GET", r"wp/v2/(categories|tags)/(\d+)", lambda kind, n: self._term(kind, int(n))),
            ("GET", r"wp/v2/media", lambda: self._media(query)),
            ("POST", r"wp/v2/media", lambda: self._upload(request)),
            ("POST", r"wp/v2/media/(\d+)", lambda n: self._describe(int(n), request)),
            ("GET", r"wp/v2/(posts|pages)", lambda kind: self._list(kind, query)),
            ("POST", r"wp/v2/(posts|pages)", lambda kind: self._create(kind, json.loads(request.content))),
            ("GET", r"wp/v2/(?:posts|pages)/(\d+)", lambda n: self._read(int(n))),
            ("POST", r"wp/v2/(?:posts|pages)/(\d+)", lambda n: self._update(int(n), body())),
            ("GET", r"wp/v2/(?:posts|pages)/(\d+)/revisions", lambda n: self._revisions(int(n))),
            ("POST", r"rankmath/v1/updateMeta", lambda: self._rank_math(json.loads(request.content))),
        ]
        for method, pattern, answer in routes:
            found = re.fullmatch(pattern, path)
            if request.method == method and found:
                data = answer(*found.groups())
                if isinstance(data, httpx.Response):
                    return data
                made = method == "POST" and path in ("wp/v2/media", "wp/v2/posts", "wp/v2/pages")
                return httpx.Response(201 if made else 200, json=data)
        other = next((name for name, kind in self.types.items() if path == self._listed_at(kind)), None)
        if other and request.method == "GET":
            data = self._list(other, query)
            return data if isinstance(data, httpx.Response) else httpx.Response(200, json=data)
        return refused(404, "rest_no_route", "No route was found matching the URL and request method.")

    @staticmethod
    def _listed_at(kind: dict) -> str:
        return f"{kind.get('rest_namespace', 'wp/v2')}/{kind['rest_base']}"

    def _types(self, query) -> dict:
        mine = {
            "post": {"rest_base": "posts", "rest_namespace": "wp/v2"},
            "page": {"rest_base": "pages", "rest_namespace": "wp/v2"},
            "attachment": {"rest_base": "media", "rest_namespace": "wp/v2"},
            "wp_block": {"rest_base": "blocks", "rest_namespace": "wp/v2"},
        }
        if query.get("context") == "edit" and self.author:
            del mine["page"]
        found = mine | self.types
        if query.get("context") != "edit":
            # It says this only of those the user may edit, when asked for them.
            found = {n: {k: v for k, v in kind.items() if k != "viewable"} for n, kind in found.items()}
        return found

    def _terms(self, kind: str, query) -> list[dict]:
        if "include" not in query:
            assert int(query["per_page"]) <= 100
            words = query.get("search", "").lower()
            rows = [self._term(kind, n) for n, name in self.terms[kind].items() if words in name.lower()]
            return sorted(rows, key=lambda row: row["name"])
        wanted = [int(n) for n in query["include"].split(",")]
        return [{"id": n} for n in wanted if n in self.terms[kind]]

    def _term(self, kind: str, term_id: int) -> dict:
        # It gives names as HTML.
        return {"id": term_id, "name": self.terms[kind][term_id].replace("&", "&amp;")}

    def _add_term(self, kind: str, body: dict) -> Any:
        name = body["name"].replace("&amp;", "&")
        there = next((n for n, had in self.terms[kind].items() if had.lower() == name.lower()), None)
        if there is not None:
            answer = refused(400, "term_exists", "A term with the name provided already exists.")
            data = {**answer.json(), "data": {"status": 400, "term_id": there}}
            return httpx.Response(400, json=data)
        self._next += 1
        self.terms[kind][self._next] = name
        return httpx.Response(201, json=self._term(kind, self._next))

    def _media(self, query) -> list[dict]:
        if "slug" in query:
            return [m for m in self.media if m["slug"] == query["slug"]]
        return [m for m in self.media if str(m["id"]) in query["include"].split(",")]

    def _upload(self, request: httpx.Request) -> dict:
        name = re.fullmatch(r'attachment; filename="([^"]+)"', request.headers["content-disposition"])[1]
        self._next += 1
        row = {
            "id": self._next,
            "slug": name.rsplit(".", 1)[0],
            "source_url": f"{SITE}/wp-content/uploads/2026/12/{name}",
            "bytes": len(request.content),
            "kind": request.headers["content-type"],
        }
        self.media.append(row)
        return row

    def _describe(self, media_id: int, request: httpx.Request) -> dict:
        row = next(m for m in self.media if m["id"] == media_id)
        row.update(json.loads(request.content))
        return row

    def add_post(self, title: str, slug: str = "", **more: Any) -> dict:
        """A post as WordPress would make it: a taken slug gets a number."""
        self._next += 1
        # A page can have a post's slug.
        kind = more.get("type", "post")
        taken, given, n = {p["slug"] for p in self.posts if p["type"] == kind}, slug, 2
        while given and given in taken:
            given, n = f"{slug}-{n}", n + 1
        at, body = self.now.strftime("%Y-%m-%dT%H:%M:%S"), more.get("body", {})
        row = {
            "id": self._next,
            "link": f"{SITE}/?p={self._next}",
            "status": "draft",
            "type": "post",
            "slug": given,
            "date_gmt": at,
            "modified_gmt": at,
            "title": {"raw": title},
            "author": 2,
            "meta": {"footnotes": ""},
            "content": {"raw": body.get("content", "")},
            "excerpt": {"raw": body.get("excerpt", "")},
            "categories": body.get("categories", [1]),
            "tags": body.get("tags", []),
            "featured_media": body.get("featured_media", 0),
            "revisions": [],
            # Whether someone chose its date. A draft's otherwise moves with each save.
            "dated": "date_gmt" in more,
            "parent": 0,
            **more,
        }
        self.posts.append(row)
        return row

    def _create(self, kind: str, body: dict) -> dict:
        meta: dict = {}
        more: dict = {}
        if self.seo in SEO_META:
            meta = dict(SEO_META[self.seo])
        elif self.seo == "aioseo":
            more["aioseo_meta_data"] = {
                **AIOSEO,
                **body.get("aioseo_meta_data", {}),
            }
        # It drops keys it doesn't know, and says nothing.
        meta |= {k: v for k, v in body.get("meta", {}).items() if k in meta}
        made = self.add_post(
            body["title"],
            "" if self.contributor else body.get("slug", ""),
            **self._dated(body["status"], body.get("date_gmt", "")),
            type=kind.removesuffix("s"),
            meta=meta,
            body=body,
            **more,
        )
        return self._read(made["id"])

    def _dated(self, status: str, date: str) -> dict:
        """Its date decides between published and scheduled, whichever was asked for."""
        now = self.now.strftime("%Y-%m-%dT%H:%M:%S")
        if status in ("future", "publish"):
            status = "future" if date > now else "publish"
        return {"status": status} | ({"date_gmt": date} if date else {})

    def _list(self, kind: str, query) -> Any:
        named = kind if kind in self.types else kind.removesuffix("s")
        rows = [p for p in self.posts if p["type"] == named and p["status"] != "trash"]
        editing = query.get("context") == "edit"
        if self.author and named == "page" and "status" in query:
            return no_status()
        if editing:
            assert query["status"] == "any"
            rows = [p for p in rows if self._theirs(p)]
        else:
            assert "status" not in query  # which is what is published
            rows = [p for p in rows if p["status"] == "publish"]
        if "slug" in query:
            rows = [p for p in rows if p["slug"] in query["slug"].split(",")]
        if "include" in query:
            rows = [p for p in rows if str(p["id"]) == query["include"]]
        if "search" in query:
            assert query["search_columns"] == "post_title"
            rows = [p for p in rows if query["search"].lower() in p["title"]["raw"].lower()]
        rows = [p for p in rows if str(p["author"]) == query.get("author", str(p["author"]))]
        rows = [p for p in rows if str(p["parent"]) == query.get("parent", str(p["parent"]))]
        rows = sorted(rows, key=lambda p: -p["id"])[: int(query["per_page"])]
        if not editing:
            named = ("id", "link", "status", "type", "slug", "date_gmt", "modified_gmt", "parent")
            return [{k: row[k] for k in named} | {"title": {"rendered": row["title"]["raw"]}} for row in rows]
        return [row | self._pattern(row) for row in rows]

    def _theirs(self, row: dict) -> bool:
        return self.edits_others or row["author"] == 2

    def _read(self, post_id: int) -> Any:
        row = next((p for p in self.posts if p["id"] == post_id), None)
        if row is None:
            return refused(404, "rest_post_invalid_id", "Invalid post ID.")
        if not self._theirs(row):
            return refused(403, "rest_forbidden_context", "Sorry, you are not allowed to edit this post.")
        old = row["revisions"]
        links = {"version-history": [{"count": len(old)}]}
        if old:
            links["predecessor-version"] = [{"id": old[-1]}]
        return {k: v for k, v in row.items() if k != "body"} | {"_links": links} | self._pattern(row)

    def _pattern(self, row: dict) -> dict:
        year, month, _ = row["date_gmt"][:10].split("-")
        pattern = self.address.replace("{y}", year).replace("{m}", month).replace("{id}", str(row["id"]))
        slugs = [self.terms["categories"][n].lower() for n in row["categories"]]
        pattern = pattern.replace("{category}", slugs[0]).replace("{author}", "sam-writes")
        embedded = {"author": [{"slug": "sam-writes"}], "wp:term": [[{"slug": slug} for slug in slugs], []]}
        return {
            "date": row["date_gmt"],
            "modified": row["modified_gmt"],
            "permalink_template": pattern,
            "_embedded": embedded,
        }

    def switch_seo(self, plugin: str) -> None:
        """One SEO plugin off and another on. No post is saved: each just answers with other fields,
        as WordPress 7.2 does."""
        self.seo = plugin
        for row in self.posts:
            row["meta"] = dict(SEO_META.get(plugin, {}))
            row.pop("aioseo_meta_data", None)
            if plugin == "aioseo":
                # Nothing kept for this post yet.
                row["aioseo_meta_data"] = []

    def edit(self, row: dict, **fields: Any) -> None:
        """Someone, or a request, saves the post. It keeps the version it makes, if the text is new."""
        content = fields.pop("content", row["content"]["raw"])
        if content != row["content"]["raw"] and self.keeps_versions:
            self._next += 1
            row["revisions"].append(self._next)
        at = self.now.strftime("%Y-%m-%dT%H:%M:%S")
        row.update(fields, content={"raw": content}, modified_gmt=at)
        if "date_gmt" in fields and fields["date_gmt"] != at:
            row["dated"] = True
        elif not row["dated"] and row["status"] in ("draft", "pending"):
            row["date_gmt"] = at

    def _update(self, post_id: int, body: dict) -> Any:
        row = next((p for p in self.posts if p["id"] == post_id), None)
        if row is None:
            return self._read(post_id)
        meta = row["meta"] | {k: v for k, v in body.get("meta", {}).items() if k in row["meta"]}
        names = ("slug", "status", "date_gmt", "categories", "tags", "featured_media")
        plain = {k: body[k] for k in names if k in body}
        dated = plain.get("date_gmt", row["date_gmt"])
        plain |= {"status": self._dated(plain.get("status", row["status"]), dated)["status"]}
        if "excerpt" in body:
            plain["excerpt"] = {"raw": body["excerpt"]}
        if "aioseo_meta_data" in body and "aioseo_meta_data" in row:
            kept = row["aioseo_meta_data"] or dict(AIOSEO)
            plain["aioseo_meta_data"] = kept | body["aioseo_meta_data"]
        self.edit(row, content=body["content"], title={"raw": body["title"]}, meta=meta, body=body, **plain)
        return self._read(post_id)

    def _revisions(self, post_id: int) -> Any:
        return [
            {"id": n, "slug": f"{post_id}-revision-v1"} for n in reversed(self._row(post_id)["revisions"])
        ]

    def _row(self, post_id: int) -> dict:
        return next(p for p in self.posts if p["id"] == post_id)

    def _rank_math(self, body: dict) -> dict:
        self.rank_math[body["objectID"]] = body["meta"]
        return {"slug": True, "schemas": []}


def refused(status: int, code: str, message: str) -> httpx.Response:
    return httpx.Response(status, json={"code": code, "message": message, "data": {"status": status}})


def no_status() -> httpx.Response:
    """What WordPress 7.2 says to `status=any` from someone who can't edit that type: a bad
    parameter, with the missing permission inside."""
    inside = {"code": "rest_forbidden_status", "message": "Status is forbidden.", "data": {"status": 403}}
    data = {"status": 400, "params": {"status": "Status is forbidden."}, "details": {"status": inside}}
    message = "Invalid parameter(s): status"
    return httpx.Response(400, json={"code": "rest_invalid_param", "message": message, "data": data})


def web_page(status: int) -> httpx.Response:
    """An answer from a web server or firewall in front of WordPress."""
    return httpx.Response(status, text="<html>No", headers={"content-type": "text/html"})
