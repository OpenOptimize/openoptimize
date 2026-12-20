#!/usr/bin/env bash
# Upload limits: the web server's body limit, PHP's post_max_size and
# WordPress's upload_size_limit, each set to 100 KB in turn and then undone.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/.."
as_www() { docker compose exec -T -u 33 wordpress "$@"; }
as_root() { docker compose exec -T wordpress "$@"; }

as_www cp .htaccess /tmp/htaccess.spike
as_www sh -c '{ echo "LimitRequestBody 102400"; cat /tmp/htaccess.spike; } > .htaccess'
(cd "$here" && python3 media.py limit-apache)
as_www cp /tmp/htaccess.spike .htaccess

echo "post_max_size=100K" | as_root tee /usr/local/etc/php/conf.d/zz-spike.ini >/dev/null
docker compose restart wordpress >/dev/null 2>&1
until curl -s -o /dev/null http://localhost:8260/; do sleep 1; done
(cd "$here" && python3 media.py limit-php)
echo "" | as_root tee /usr/local/etc/php/conf.d/zz-spike.ini >/dev/null
docker compose restart wordpress >/dev/null 2>&1
until curl -s -o /dev/null http://localhost:8260/; do sleep 1; done

as_www mkdir -p wp-content/mu-plugins
echo '<?php add_filter("upload_size_limit", fn() => 102400);' | as_www tee wp-content/mu-plugins/spike-limit.php >/dev/null
(cd "$here" && python3 media.py limit-wp)
echo '<?php' | as_www tee wp-content/mu-plugins/spike-limit.php >/dev/null
