#!/usr/bin/env bash
# paperclip_service_account.sh — make a Paperclip account that reaches one company only, with its own key.
# Runbook: docs/dev_framework/runbooks/paperclip-service-account.md. Run on the Paperclip server, as root.
#
#   paperclip_service_account.sh <project> <company-id> [admin-env-file]
#
# <project>        lower-case name, used in the account's name and the output file
# <company-id>     the Paperclip company the account may reach
# admin-env-file   a file setting PAPERCLIP_API_URL and PAPERCLIP_API_KEY for an admin of that company
#                  (default /etc/paperclip-housekeep-<project>.env). Used for one invite and nothing else.
#
# Writes /etc/qa-service/<project>.env (root, 600): QA_BOARD_USER, QA_BOARD_PASSWORD, QA_BOARD_API_KEY.
# Prints no secret. Stops without changing anything when the account or the file already exists.
# Settings: PAPERCLIP_DB_CONTAINER (default paperclip-db), QA_SERVICE_ENV_DIR (default /etc/qa-service),
# QA_ACCOUNT_DOMAIN (default draglabs.com; the sign-in name needs no mailbox), QA_ACCOUNT_ROLE (default operator).
set -u
umask 077
exec </dev/null   # no command below may read this script's own input

P="${1:-}"; CID="${2:-}"; ADMIN_ENV="${3:-/etc/paperclip-housekeep-$P.env}"
[[ "$P" =~ ^[a-z][a-z0-9-]*$ && "$CID" =~ ^[0-9a-f-]{36}$ ]] || { echo "usage: $0 <project> <company-id> [admin-env-file]" >&2; exit 2; }
[[ -r "$ADMIN_ENV" ]] || { echo "cannot read $ADMIN_ENV" >&2; exit 2; }
DBC="${PAPERCLIP_DB_CONTAINER:-paperclip-db}"; OUT_DIR="${QA_SERVICE_ENV_DIR:-/etc/qa-service}"
EMAIL="qa-service-$P@${QA_ACCOUNT_DOMAIN:-draglabs.com}"; ROLE="${QA_ACCOUNT_ROLE:-operator}"
OUT="$OUT_DIR/$P.env"

dbenv() { docker inspect "$DBC" --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n "s/^$1=//p"; }
DBU="$(dbenv POSTGRES_USER)"; DBN="$(dbenv POSTGRES_DB)"; DBN="${DBN:-$DBU}"
q() { docker exec "$DBC" psql -U "$DBU" -d "$DBN" -At -v ON_ERROR_STOP=1 -c "$1"; }

[[ ! -e "$OUT" ]] || { echo "$OUT exists; nothing changed" >&2; exit 1; }
[[ "$(q "select count(*) from \"user\" where email='$EMAIL'")" == 0 ]] || { echo "a user $EMAIL exists; nothing changed" >&2; exit 1; }

# shellcheck disable=SC1090
. "$ADMIN_ENV"
O="${PAPERCLIP_API_URL%/}"; O="${O%/api}"; B="$O/api"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
printf 'header = "Authorization: Bearer %s"\n' "$PAPERCLIP_API_KEY" > "$T/adm.cfg"
adm() { curl -s -m 20 -K "$T/adm.cfg" "$@"; }
usr() { curl -s -m 20 -b "$T/jar" -H "Origin: $O" "$@"; }
field() { python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]) or '')" "$1" "$2"; }

# 1. The user and its credential, straight into the database: with sign-up off, no API call makes a user.
#    The hash is Better Auth's own: scrypt N=16384 r=16 p=1, 64 bytes, the salt's hex text as the salt.
python3 - "$T" "$P" "$EMAIL" <<'PY'
import hashlib, os, secrets, string, sys, unicodedata
t, p, email = sys.argv[1:4]
al = string.ascii_letters + string.digits
uid = "".join(secrets.choice(al) for _ in range(32)); aid = "".join(secrets.choice(al) for _ in range(32))
pw = secrets.token_urlsafe(30); salt = secrets.token_hex(16)
key = hashlib.scrypt(unicodedata.normalize("NFKC", pw).encode(), salt=salt.encode(), n=16384, r=16, p=1, dklen=64, maxmem=128 * 16384 * 16 * 2)
open(os.path.join(t, "pw"), "w").write(pw)
open(os.path.join(t, "sql"), "w").write(f"""begin;
insert into "user"(id,name,email,email_verified,created_at,updated_at) values ('{uid}','QA service ({p})','{email}',true,now(),now());
insert into account(id,account_id,provider_id,user_id,password,created_at,updated_at,issuer)
  select '{aid}','{uid}','credential','{uid}','{salt}:{key.hex()}',now(),now(),issuer from account where provider_id='credential' limit 1;
commit;
""")
PY
docker exec -i "$DBC" psql -U "$DBU" -d "$DBN" -At -v ON_ERROR_STOP=1 < "$T/sql" >/dev/null || { echo "the database refused the two rows; nothing else was done" >&2; exit 1; }
echo "1 user and credential rows added: $EMAIL"

# 2. From here on, Paperclip's own routes. Sign in as the new user.
PW="$(cat "$T/pw")" python3 -c "import json,os,sys; json.dump({'email':sys.argv[1],'password':os.environ['PW']},open(sys.argv[2],'w'))" "$EMAIL" "$T/signin.json"
code="$(curl -s -m 20 -o /dev/null -w '%{http_code}' -c "$T/jar" -H "Origin: $O" -H 'Content-Type: application/json' --data-binary @"$T/signin.json" "$B/auth/sign-in/email")"
echo "2 sign-in as the new user: HTTP $code"; [[ "$code" == 200 ]] || { echo "sign-in failed: the password hash does not match what this Paperclip expects. Remove the two rows (runbook, 'To remove')." >&2; exit 1; }

# 3. An admin invites a human with the role; the new user accepts; an admin approves if the board asks.
code="$(adm -o "$T/inv.json" -w '%{http_code}' -H 'Content-Type: application/json' -d "{\"allowedJoinTypes\":\"human\",\"humanRole\":\"$ROLE\"}" "$B/companies/$CID/invites")"
echo "3 invite ($ROLE): HTTP $code"; TOKEN="$(field "$T/inv.json" token)"; [[ -n "$TOKEN" ]] || { echo "no invite token" >&2; exit 1; }
code="$(usr -o "$T/acc.json" -w '%{http_code}' -H 'Content-Type: application/json' -d '{"requestType":"human"}' "$B/invites/$TOKEN/accept")"
echo "4 accept: HTTP $code, $(field "$T/acc.json" status)"
if [[ "$(field "$T/acc.json" status)" == pending_approval ]]; then
  code="$(adm -o /dev/null -w '%{http_code}' -X POST "$B/companies/$CID/join-requests/$(field "$T/acc.json" id)/approve")"; echo "  approved by the admin: HTTP $code"
fi

# 4. The new user makes its own key. It is shown once; it goes to the file and nowhere else.
code="$(usr -o "$T/key.json" -w '%{http_code}' -H 'Content-Type: application/json' -d "{\"name\":\"qa-service\",\"requestedCompanyId\":\"$CID\"}" "$B/board-api-keys")"
echo "5 its own key: HTTP $code"; KEY="$(field "$T/key.json" token)"; [[ -n "$KEY" ]] || { echo "no key returned" >&2; exit 1; }
mkdir -p "$OUT_DIR"; chmod 700 "$OUT_DIR"
PW="$(cat "$T/pw")" KEY="$KEY" python3 - "$OUT" "$P" "$EMAIL" <<'PY'
import os, sys
out, p, email = sys.argv[1:4]
fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
os.write(fd, f"# Paperclip account for the QA service, {p} only.\nQA_BOARD_USER={email}\nQA_BOARD_PASSWORD={os.environ['PW']}\nQA_BOARD_API_KEY={os.environ['KEY']}\n".encode())
os.close(fd)
PY
echo "6 stored: $(stat -c '%n %U %a' "$OUT")"

# 5. Proof: what the new key reaches, and that it reaches no other company.
printf 'header = "Authorization: Bearer %s"\n' "$KEY" > "$T/new.cfg"
new() { curl -s -m 20 -K "$T/new.cfg" "$@"; }
new "$B/cli-auth/me" | python3 -c "import json,sys; d=json.load(sys.stdin); print('7 the key: instance admin', d.get('isInstanceAdmin'), '; companies', d.get('companyIds'))"
for path in "issues?limit=1" labels "heartbeat-runs?limit=1" agents; do echo "  its company, ${path%%\?*}: HTTP $(new -o /dev/null -w '%{http_code}' "$B/companies/$CID/$path")"; done
adm "$B/companies" | python3 -c "import json,sys; [print(x['id']) for x in json.load(sys.stdin)]" > "$T/all"
fail=0
while read -r other; do
  [[ "$other" == "$CID" ]] && continue
  code="$(new -o /dev/null -w '%{http_code}' "$B/companies/$other/issues?limit=1")"; echo "  another company ($other): HTTP $code"
  [[ "$code" == 403 ]] || fail=1
done < "$T/all"

# The invite was used by its acceptance. Other active invites of the company are other people's: left alone.
(( fail )) && { echo "THE KEY REACHES ANOTHER COMPANY. Revoke it now (runbook, 'To remove')." >&2; exit 1; }
echo "done. No write was tested: try a comment and a ticket update on a throwaway ticket before relying on it."
