#!/usr/bin/env bash
# End-to-end run of the debug agent against dev/mock_server.py (macOS).
#   1) enrol + accept policy, then exit
#   2) restart (clock offset forgotten → the server's clock_skew reply is handled), then a short
#      working day: check in, ~1 minute of activity, Lunch break, check out, flush the queues.
# The mock's clock runs 15 minutes ahead (--skew 900) so every timestamp must be server-corrected.
set -euo pipefail
cd "$(dirname "$0")/.."

APP=src-tauri/target/debug/bundle/macos/mDesk.app/Contents/MacOS/mdesk-agent
[ -x "$APP" ] || { echo "build first: npm run build:debug"; exit 1; }
PORT=${PORT:-8765}
DATA=$(mktemp -d -t mdesk-e2e)
LOG=dev/.e2e-mock.log

python3 -I dev/mock_server.py --port "$PORT" --skew 900 --no-domains >"$LOG" 2>&1 &
MOCK=$!
trap 'kill $MOCK 2>/dev/null || true; rm -rf "$DATA"' EXIT
sleep 1

# MDESK_FAKE_SCREEN: no real screen is captured (no permission prompt, nothing private sent).
export MDESK_DEV=1 MDESK_NO_PROMPT=1 MDESK_FAKE_SCREEN=1 MDESK_DATA_DIR="$DATA"

echo "== phase 1: enrol"
MDESK_DEV_SCRIPT="enroll http://127.0.0.1:$PORT TEST-CODE; wait 2; accept; status; exit" "$APP" 2>&1 | grep -E "^\[(dev-script|mdesk)\]"
echo "agent.json mode: $(stat -f %Lp "$DATA/agent.json")"

echo "== phase 2: working day"
MDESK_DEV_SCRIPT="heartbeat; check_in; wait 65; status; start_break Lunch; wait 12; end_break; wait 20; check_out; wait 8; flush; status; exit" \
  "$APP" 2>&1 | grep -E "^\[(dev-script|mdesk)\]"

echo "== mock summary"
curl -s "http://127.0.0.1:$PORT/_mock/summary"
echo
kill $MOCK; wait $MOCK 2>/dev/null || true
echo "== mock log"
cat "$LOG"
