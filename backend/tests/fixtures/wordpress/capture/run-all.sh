#!/usr/bin/env bash
# Rebuilds the throwaway WordPress from nothing and captures every fixture.
# Spike only (#260): needs Docker and Python 3, and reaches nothing but
# wordpress.org (for the plugins) and the local container.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/.."
wp() { docker compose -f "$here/../compose.yaml" run --rm -q cli "$@"; }

docker compose down -v --remove-orphans
docker compose up -d
# The image caches PHP files for 2 seconds, so a config or plugin change could
# miss the next request. Re-check files on every request instead.
echo "opcache.revalidate_freq=0" | docker compose exec -T -u root wordpress \
  tee /usr/local/etc/php/conf.d/zz-spike-opcache.ini >/dev/null
docker compose restart wordpress >/dev/null 2>&1
until wp db query "SELECT 1" >/dev/null 2>&1; do sleep 2; done

wp core install --url=http://localhost:8260 --title=Spike --admin_user=admin \
  --admin_password=spike-admin-pw --admin_email=admin@example.invalid --skip-email
for role in editor author contributor; do
  wp user create "$role" "$role@example.invalid" --role="$role" --user_pass="spike-$role-pw" >/dev/null
done
wp plugin install wordpress-seo --version=29.1
wp plugin install seo-by-rank-math --version=1.0.285
wp plugin install all-in-one-seo-pack --version=5.0.7
wp plugin install wp-seopress --version=10.5.2
wp plugin install autodescription --version=5.2.3

cd "$here"
# A production-type install on plain http with plain permalinks first.
wp config set WP_ENVIRONMENT_TYPE production --type=constant
python3 connect.py http
# Then what a site owner normally has: pretty permalinks. "local" lets
# application passwords work over plain http, standing in for https.
wp config set WP_ENVIRONMENT_TYPE local --type=constant
wp rewrite structure '/%postname%/' --hard
python3 connect.py local
python3 authorize.py
python3 media.py upload
bash limits.sh
python3 terms.py
python3 posts.py
for plugin in yoast rankmath aioseo seopress tsf; do python3 seo.py "$plugin"; done
python3 faults.py
python3 yoast_versions.py
echo "Done. Check blocks/editor-check.json by hand: see the README."
