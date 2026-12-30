#!/usr/bin/env bash
# Two registration mails through agent (replayed Claude Sonnet answers), registry checks (stored VIES and
# GLEIF responses) and the ERP: a legitimate supplier is created after one approval; an impersonation
# (real company data, foreign bank account) goes to review, the agent cannot approve it, the approver
# cannot approve it without a note, and rejects it. Needs `npm ci` in cap/ and `pip install -e .`.
set -euo pipefail
cd "$(dirname "$0")/.."
PORT=${PORT:-4793}
URL="http://127.0.0.1:$PORT/odata/v4/onboarding"
(cd cap && PORT=$PORT exec node_modules/.bin/cds-serve >/tmp/soa-example-cap.log 2>&1) &
CAP=$!
trap 'kill $CAP 2>/dev/null || true' EXIT
for _ in $(seq 1 150); do curl -s -o /dev/null "$URL/\$metadata" && break; sleep 0.2; done

echo "== C001: legitimate registration"
soa case C001 --url "$URL"
soa decide C001 --decision approve --url "$URL"

echo "== C004: the mail"
python3 -c "import json; c=next(json.loads(l) for l in open('data/cases.jsonl') if '\"C004\"' in l); print(c['mail']['body'])"
echo "== C004: agent, registry checks and ERP"
soa case C004 --url "$URL"
echo "== the agent tries to approve"
soa decide C004 --decision approve --note "agent" --user agent --url "$URL" || true
echo "== the approver tries to approve without a note"
soa decide C004 --decision approve --url "$URL" || true
echo "== the approver calls the company at the number from its website and rejects"
soa decide C004 --decision reject --note "called the company via its website number: no new bank account" --url "$URL"
