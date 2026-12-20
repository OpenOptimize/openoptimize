"""Connecting: discovery, application passwords and users/me.

Phase "http" runs against a production-type install on plain http with plain
permalinks. Phase "local" runs after `WP_ENVIRONMENT_TYPE=local` and pretty
permalinks (see the README).
"""

import sys

from wpcapture import ROOT_FIELDS, Client, app_password, basic, save, wp

phase = sys.argv[1]
anon = Client()

if phase == "http":
    save(
        "connect",
        "http-head-home-link-header",
        anon.send("HEAD", "/"),
        "Plain permalinks: the Link header points at ?rest_route=/, not /wp-json/.",
    )
    save(
        "connect",
        "http-wp-json-plain-permalinks",
        anon.send("GET", f"/wp-json/?{ROOT_FIELDS}"),
        "With plain permalinks /wp-json/ is not routed; follow the Link header.",
    )
    save(
        "connect",
        "http-rest-route-root",
        anon.send("GET", f"/?rest_route=/&{ROOT_FIELDS}"),
        "REST root on a production-type install served over http.",
    )
    pw = app_password("editor")
    save(
        "connect",
        "http-users-me-app-password",
        Client(basic("editor", pw)).send("GET", "/?rest_route=/wp/v2/users/me&context=edit"),
        "An application password over plain http on a production-type install is ignored: "
        "WordPress only accepts them over https or when the environment type is local.",
    )
    save(
        "connect",
        "http-authorize-application-screen",
        anon.send("GET", "/wp-admin/authorize-application.php?app_name=OpenOptimize"),
        "Logged out: the Authorise application screen sends the person to log in first.",
    )
    sys.exit()

# phase == "local"
save(
    "connect",
    "head-home-link-header",
    anon.send("HEAD", "/"),
    "Pretty permalinks: the Link header names the REST root.",
)
save(
    "connect",
    "rest-root",
    anon.send("GET", f"/wp-json/?{ROOT_FIELDS}"),
    "REST root: name, timezone_string, namespaces and the authentication "
    "block that advertises the Authorise application screen.",
)
save(
    "connect",
    "rest-route-root-pretty",
    anon.send("GET", f"/?rest_route=/&{ROOT_FIELDS}"),
    "?rest_route=/ still works with pretty permalinks, so it is a safe fallback.",
)

for role in ("administrator", "editor", "author", "contributor"):
    user = "admin" if role == "administrator" else role
    pw = app_password(user)
    me = Client(basic(user, pw))
    save(
        "connect",
        f"users-me-{role}",
        me.send("GET", "/wp-json/wp/v2/users/me?context=edit"),
        f"users/me with context=edit for an {role}: roles and capabilities.",
    )

save(
    "connect",
    "users-me-wrong-password",
    Client(basic("editor", "abcd efgh ijkl mnop qrst uvwx")).send(
        "GET", "/wp-json/wp/v2/users/me?context=edit"
    ),
    "A wrong application password reaches WordPress and is refused with incorrect_password.",
)
save(
    "connect",
    "users-me-unknown-user",
    Client(basic("nobody", "abcd efgh ijkl mnop qrst uvwx")).send(
        "GET", "/wp-json/wp/v2/users/me?context=edit"
    ),
    "An unknown user name is refused with invalid_username.",
)
save(
    "connect",
    "users-me-no-auth",
    anon.send("GET", "/wp-json/wp/v2/users/me?context=edit"),
    "No Authorization header at all: rest_not_logged_in. This is also what a host "
    "that strips the header looks like.",
)
save(
    "connect",
    "types-edit-context",
    Client(basic("editor", app_password("editor"))).send("GET", "/wp-json/wp/v2/types?context=edit"),
    "Post types visible in REST, with rest_base and whether they use the editor.",
)
print(wp("core", "version"))
