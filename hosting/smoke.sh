set -euo pipefail
export HOOK_SECRET=$(openssl rand -hex 32)
export TWIX_MAIN=$(openssl rand -hex 32)
php -S 127.0.0.1:8679 -t public > /dev/null 2>&1 &
server=$!
trap 'kill "$server"' EXIT
sleep 1
base=http://127.0.0.1:8679
test "$(curl -s -o /dev/null -w '%{http_code}' -d '{}' "$base/webhook.php")" = 403
test "$(curl -s -o /dev/null -w '%{http_code}' -d '{}' "$base/bridge.php")" = 403
curl -fsS -H "X-Telegram-Bot-Api-Secret-Token: $HOOK_SECRET" -d '{"update_id":499,"pre_checkout_query":{"id":"abc","from":{"id":1},"currency":"XTR","total_amount":100,"invoice_payload":"invalid"}}' "$base/webhook.php" | grep '"ok":false'
echo PASS HTTP
mysql -h127.0.0.1 -uroot -e "CREATE DATABASE migration"
mysql -h127.0.0.1 -uroot migration < schema.sql
export DSN="mysql:host=127.0.0.1;dbname=migration;charset=utf8mb4"
python3 - <<'PY'
import sqlite3
with sqlite3.connect('/tmp/old.db') as db:
 db.executescript("""
 CREATE TABLE users AS SELECT 41 tg,'11111111-1111-1111-1111-111111111111' uuid,'Demo' nick,150 balance,'coal' rank,null promo;
 CREATE TABLE goods AS SELECT 17 id,'Demo' name,123 price;
 CREATE TABLE categories AS SELECT 1 id,'Demo' title;
 CREATE TABLE promos AS SELECT 'ABC' code,20 percent,3 remaining;
 CREATE TABLE orders AS SELECT 'order1' id,41 tg,'buy' kind,'Test' title,-12 delta,'{}' body,'running' status,1 created;
 CREATE TABLE audit AS SELECT 41 actor,'test' event;
 """)
PY
php manage.php import /tmp/old.db
php -r 'require "core.php"; if(user(41)["balance"]!=150 || getv("goods",17)["price"]!=123 || !one("SELECT id FROM orders WHERE status=\"review\"")) exit(1);'
echo PASS migration
