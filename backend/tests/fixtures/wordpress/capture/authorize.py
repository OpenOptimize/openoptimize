"""The core Authorise application screen, driven as a logged-in person would.

Uses the screen's no-JavaScript form, which sends the same redirect the
JavaScript version builds in the browser.
"""

import html as html_lib
import json
import re
import urllib.parse

from wpcapture import OUT, SITE, Client, basic, save, secret, wp

APP_ID = "5f0c8a52-2d4e-4b39-9d55-0b5a3c1f7e21"
RETURN = "http://localhost:9260/publishing/wordpress/callback?state=st-1234"
TEST_PW = secret("spike-editor-pw", "{{LOGIN_PASSWORD}}")

browser = Client(cookies=True)
browser.send("GET", "/wp-login.php", auth=False)
save(
    "authorize",
    "login",
    browser.send(
        "POST",
        "/wp-login.php",
        form={"log": "editor", "pwd": TEST_PW, "testcookie": "1", "redirect_to": SITE + "/wp-admin/"},
        headers={"Cookie": "wordpress_test_cookie=WP%20Cookie%20check"},
        auth=False,
    ),
    "Logging in to wp-admin with a browser session (spike only; OpenOptimize never does this).",
)


FORM_VALUES: dict[str, str] = {}


def screen(name: str, params: dict[str, str], note: str) -> str:
    query = urllib.parse.urlencode(params)
    ex = browser.send("GET", f"/wp-admin/authorize-application.php?{query}", auth=False)
    html = ex["response"]["text"] or ""
    form = re.search(r"<form action=\"[^\"]*authorize-application\.php\".*?</form>", html, re.S)
    errors = re.findall(r'<div[^>]*class="notice notice-error[^"]*"[^>]*>(.*?)</div>', html, re.S)
    # Keep what the screen decided, not WordPress's markup: the text of any
    # error notice, and the form's hidden fields and buttons as name=value lines.
    fields = re.findall(
        r'<(?:input|button)[^>]*name="(\w+)"[^>]*value="([^"]*)"', form.group(0) if form else ""
    )
    kept = [re.sub(r"<[^>]+>", "", e).strip() for e in errors]
    kept += [f"{field}={html_lib.unescape(value)}" for field, value in fields]
    ex["response"]["text"] = "\n".join(kept) or html
    save("authorize", name, ex, note, text_limit=6000 if kept else 600)
    FORM_VALUES.clear()
    hidden = r'<input type="hidden" name="(\w+)" value="([^"]*)"'
    for field, value in re.findall(hidden, form.group(0) if form else ""):
        FORM_VALUES[field] = html_lib.unescape(value)
    nonce = re.search(r'name="_wpnonce" value="([0-9a-f]+)"', html)
    return nonce.group(1) if nonce else ""


nonce = screen(
    "screen-http-return-local",
    {
        "app_name": "OpenOptimize",
        "app_id": APP_ID,
        "success_url": RETURN,
        "reject_url": RETURN + "&rejected=1",
    },
    "The approval screen with an http return address on a local-type install: accepted.",
)

approve = browser.send(
    "POST",
    "/wp-admin/authorize-application.php",
    form={
        "_wpnonce": nonce,
        "_wp_http_referer": "/wp-admin/authorize-application.php",
        "action": "authorize_application_password",
        "app_id": APP_ID,
        "success_url": RETURN,
        "reject_url": RETURN + "&rejected=1",
        "app_name": "OpenOptimize",
        "approve": "Yes, I approve of this connection",
    },
    auth=False,
)
location = approve["response"]["headers"]["location"]
query = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)
password = secret(query["password"][0], "{{APP_PASSWORD}}")
save(
    "authorize",
    "approve-redirect",
    approve,
    "Approving sends a 302 to the return address with site_url, user_login and password "
    "added to its own query string, so a state value survives.",
)

save(
    "authorize",
    "approved-password-works",
    Client(basic(query["user_login"][0], password)).send("GET", "/wp-json/wp/v2/users/me?context=edit"),
    "The password from the redirect logs in at once.",
)

nonce = screen(
    "screen-reject",
    {"app_name": "OpenOptimize", "app_id": APP_ID, "success_url": RETURN},
    "No reject_url given: WordPress makes one by adding success=false.",
)
save(
    "authorize",
    "reject-redirect",
    browser.send(
        "POST",
        "/wp-admin/authorize-application.php",
        form={
            "_wpnonce": nonce,
            "action": "authorize_application_password",
            "app_id": APP_ID,
            "success_url": RETURN,
            # Sent back as the screen's form filled it in, so the value is WordPress's own.
            "reject_url": FORM_VALUES["reject_url"],
            "app_name": "OpenOptimize",
            "reject": "No, I do not approve of this connection",
        },
        auth=False,
    ),
    "Rejecting redirects to the reject address with no password.",
)

screen(
    "screen-bad-app-id",
    {"app_name": "OpenOptimize", "app_id": "not-a-uuid", "success_url": RETURN},
    "app_id must be a UUID or the screen refuses the request.",
)
screen(
    "screen-javascript-return",
    {"app_name": "OpenOptimize", "success_url": "javascript:alert(1)"},
    "Non-http return addresses are refused.",
)

# The return-address rule depends on the environment type. Ask WordPress's own
# check on a production-type install rather than standing up TLS.
CHECK = """
require_once ABSPATH . 'wp-admin/includes/user.php';
$out = ['environment' => wp_get_environment_type()];
foreach (['https://app.example.com/cb', 'http://app.example.com/cb', 'http://localhost:9260/cb',
          'http://127.0.0.1:9260/cb', 'http://[::1]:9260/cb', 'javascript:alert(1)'] as $u) {
  $r = wp_is_authorize_application_redirect_url_valid($u);
  $out['urls'][$u] = is_wp_error($r) ? $r->get_error_code() : 'accepted';
}
echo json_encode($out);
"""
results = []
for env in ("production", "local"):
    wp("config", "set", "WP_ENVIRONMENT_TYPE", env, "--type=constant")
    results.append(json.loads(wp("eval", CHECK)))
path = OUT / "authorize" / "return-address-rule.json"
path.write_text(
    json.dumps(
        {
            "name": "return-address-rule",
            "note": "wp_is_authorize_application_redirect_url_valid() as run by WP-CLI. On a "
            "production-type install an http return address is refused unless its host is "
            "127.0.0.1 or [::1]; 'localhost' is not treated as loopback.",
            "kind": "wp-cli",
            "results": results,
        },
        indent=2,
    )
    + "\n"
)
print("authorize/return-address-rule: wp-cli")
