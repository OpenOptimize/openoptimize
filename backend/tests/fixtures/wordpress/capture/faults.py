"""Known faults, each set up on the spike WordPress and then undone.

The set-up mirrors what hosts and security plugins do: an Apache rule that
drops the Authorization header, a filter that switches application passwords
off, and filters that block the REST API.
"""

import subprocess
import urllib.parse

from wpcapture import COMPOSE_DIR, ROOT_FIELDS, SITE, Client, app_password, basic, save, secret, wp

secret("spike-editor-pw", "{{LOGIN_PASSWORD}}")

MU = "wp-content/mu-plugins/spike-fault.php"


def sh(*args: str, user: str = "33", stdin: str | None = None) -> None:
    subprocess.run(
        ["docker", "compose", "exec", "-T", "-u", user, "wordpress", *args],
        cwd=COMPOSE_DIR,
        input=stdin,
        text=True,
        check=True,
        capture_output=True,
    )


def mu_plugin(php: str) -> None:
    sh("mkdir", "-p", "wp-content/mu-plugins")
    sh("tee", MU, stdin="<?php\n" + php + "\n")


def clear() -> None:
    sh("tee", MU, stdin="<?php\n")


editor_pw = app_password("editor")
editor = Client(basic("editor", editor_pw))
anon = Client()
G = "faults"

# 1. The host strips the Authorization header. On CGI and FastCGI set-ups PHP
# never receives it, so PHP_AUTH_USER and friends are empty. Simulated by
# removing them before WordPress reads them.
mu_plugin(
    "unset($_SERVER['PHP_AUTH_USER'], $_SERVER['PHP_AUTH_PW'], "
    "$_SERVER['HTTP_AUTHORIZATION'], $_SERVER['REDIRECT_HTTP_AUTHORIZATION']);"
)
save(
    G,
    "header-stripped-users-me",
    editor.send("GET", "/wp-json/wp/v2/users/me?context=edit"),
    "The host drops the Authorization header, so PHP never sees the login (simulated by "
    "unsetting PHP_AUTH_USER, PHP_AUTH_PW and HTTP_AUTHORIZATION). WordPress answers "
    "rest_not_logged_in, exactly as it does for a wrong password "
    "(connect/users-me-wrong-password).",
)
save(
    G,
    "header-stripped-rest-root",
    editor.send("GET", "/wp-json/?_fields=name,authentication"),
    "The REST root still advertises application passwords, so the root alone can't reveal it.",
)
save(
    G,
    "header-stripped-create-post",
    editor.send("POST", "/wp-json/wp/v2/posts", json_body={"title": "Never arrives", "status": "draft"}),
    "Writes fail with 401 rest_cannot_create.",
)
clear()
save(
    G,
    "header-restored-users-me",
    editor.send("GET", "/wp-json/wp/v2/users/me?context=edit&_fields=id,roles"),
    "Same password once the header gets through: 200. So a 401 straight after the "
    "Authorise screen handed over a fresh password points at the header.",
)

# 2. Application passwords switched off (as security plugins do).
mu_plugin("add_filter('wp_is_application_passwords_available', '__return_false');")
save(
    G,
    "app-passwords-off-rest-root",
    anon.send("GET", "/wp-json/?_fields=name,authentication"),
    "Switched off: the REST root's authentication block is empty, with no Authorise screen "
    "address. This is the connect-time signal.",
)
save(
    G,
    "app-passwords-off-users-me",
    editor.send("GET", "/wp-json/wp/v2/users/me?context=edit"),
    "An existing application password is refused. WordPress 7.2 reports it as "
    "rest_not_logged_in, not application_passwords_disabled.",
)
browser = Client(cookies=True)
browser.send("GET", "/wp-login.php", auth=False)
browser.send(
    "POST",
    "/wp-login.php",
    form={"log": "editor", "pwd": "spike-editor-pw", "testcookie": "1"},
    headers={"Cookie": "wordpress_test_cookie=WP%20Cookie%20check"},
    auth=False,
)
query = urllib.parse.urlencode({"app_name": "OpenOptimize", "success_url": "https://app.example.com/cb"})
ex = browser.send("GET", f"/wp-admin/authorize-application.php?{query}", auth=False)
save(
    G,
    "app-passwords-off-authorize-screen",
    ex,
    "The Authorise screen says application passwords aren't available.",
    text_limit=3000,
)

mu_plugin(
    "add_filter('wp_is_application_passwords_available_for_user', fn($ok, $user) => "
    "in_array('administrator', $user->roles, true) ? $ok : false, 10, 2);"
)
save(
    G,
    "app-passwords-off-for-role",
    editor.send("GET", "/wp-json/wp/v2/users/me?context=edit"),
    "Switched off for everyone but administrators: the Editor's password is refused the same way.",
)
save(
    G,
    "app-passwords-off-for-role-rest-root",
    anon.send("GET", "/wp-json/?_fields=name,authentication"),
    "Switched off per user only: the REST root still advertises the Authorise screen.",
)

# 3. The REST API blocked for logged-out visitors (common security plugin setting).
mu_plugin("""add_filter('rest_authentication_errors', function ($result) {
    if (!empty($result)) { return $result; }
    if (!is_user_logged_in()) {
        return new WP_Error('rest_login_required', 'REST API restricted to authenticated users.',
            ['status' => 401]);
    }
    return $result;
});""")
save(
    G,
    "rest-blocked-logged-out-root",
    anon.send("GET", f"/wp-json/?{ROOT_FIELDS}"),
    "Logged out, the REST root itself is refused, so discovery has to tolerate a 401 here.",
)
save(
    G,
    "rest-blocked-logged-out-root-with-password",
    editor.send("GET", "/wp-json/?_fields=name,timezone_string,authentication"),
    "With an application password the root answers: blocking logged-out visitors doesn't stop us.",
)
save(
    G,
    "rest-blocked-logged-out-users-me",
    editor.send("GET", "/wp-json/wp/v2/users/me?context=edit&_fields=id,roles"),
    "users/me works with the password.",
)
save(
    G,
    "rest-blocked-logged-out-create-post",
    editor.send("POST", "/wp-json/wp/v2/posts", json_body={"title": "Sent while blocked", "status": "draft"}),
    "Creating a post with the password works too.",
)
save(
    G,
    "rest-blocked-logged-out-head",
    anon.send("HEAD", "/"),
    "The Link header is still sent on the home page.",
)

# 4. The REST API switched off for everyone.
mu_plugin("""add_filter('rest_authentication_errors', fn() => new WP_Error(
    'rest_disabled', 'The REST API has been disabled on this site.', ['status' => 403]));""")
save(
    G,
    "rest-disabled-users-me",
    editor.send("GET", "/wp-json/wp/v2/users/me?context=edit"),
    "A plugin that refuses every REST request: nothing can be done over REST.",
)

# 5. The REST link header and <link> tag removed, a common clean-up tweak.
mu_plugin(
    "remove_action('template_redirect', 'rest_output_link_header', 11);\n"
    "remove_action('wp_head', 'rest_output_link_wp_head', 10);"
)
save(
    G,
    "link-header-removed-head",
    anon.send("HEAD", "/"),
    "No Link header: discovery falls back to trying /wp-json/ and then /?rest_route=/.",
)
save(
    G,
    "link-header-removed-root",
    anon.send("GET", "/wp-json/?_fields=name"),
    "The REST root itself still answers at /wp-json/.",
)
clear()
print(SITE, wp("core", "version"))
