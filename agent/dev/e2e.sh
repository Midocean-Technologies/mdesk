#!/usr/bin/env bash
# End-to-end run of the debug agent against dev/mock_server.py (macOS).
#
#   1) Enrol while the mock keeps new devices "Pending Approval" (--pending; its normal heartbeat
#      is 60 s). The agent must poll every 10 s; the mock "admin" approves at +17 s; the agent
#      checks in WITHOUT a restart, ~40 s of activity, the multi-use Tea break twice, Lunch once,
#      check-out, flush.
#   2) Restart (the clock offset is forgotten, so the mock's clock_skew reply must be handled)
#      and, while that agent runs, a second launch with the same data folder: it must hand over
#      to the running agent and exit at once (single instance).
#
# The mock's clock runs 15 minutes ahead (--skew 900) so every timestamp must be server-corrected.
# MDESK_FAKE_SCREEN: no real screen is captured (no permission prompt, nothing private sent).
set -euo pipefail
cd "$(dirname "$0")/.."

APP=src-tauri/target/debug/bundle/macos/mDesk.app/Contents/MacOS/mdesk-agent
[ -x "$APP" ] || { echo "build first: npm run build:debug"; exit 1; }
PORT=${PORT:-8765}
DATA=$(mktemp -d -t mdesk-e2e)
LOG=dev/.e2e-mock.log
URL="http://127.0.0.1:$PORT"

python3 -I dev/mock_server.py --port "$PORT" --skew 900 --no-domains --pending --heartbeat 60 >"$LOG" 2>&1 &
MOCK=$!
trap 'kill $MOCK 2>/dev/null || true; rm -rf "$DATA"' EXIT
sleep 1

export MDESK_DEV=1 MDESK_NO_PROMPT=1 MDESK_FAKE_SCREEN=1 MDESK_DATA_DIR="$DATA"
only_agent_lines() { grep -E "^\[(dev-script|mdesk)\]" || true; }

echo "== phase 1: enrol → pending → approved (no restart) → working day"
(sleep 17 && curl -s -X POST "$URL/_mock/approve" >/dev/null && echo "[e2e] mock admin approved the device at +17 s") &
APPROVER=$!
MDESK_DEV_SCRIPT="enroll $URL TEST-CODE; accept; status; wait 24; status; check_in; wait 40; breaks; \
start_break Tea; wait 8; end_break; breaks; start_break Tea; wait 6; end_break; start_break Lunch; wait 5; \
end_break; breaks; wait 8; check_out; wait 8; flush; status; exit" "$APP" 2>&1 | only_agent_lines
wait $APPROVER
echo "agent.json mode: $(stat -f %Lp "$DATA/agent.json")"

echo "== phase 2: restart (clock skew) + a second launch while it runs"
MDESK_DEV_SCRIPT="heartbeat; status; wait 15; exit" "$APP" >"$DATA/first.log" 2>&1 &
FIRST=$!
sleep 6
t0=$(date +%s)
MDESK_DEV_SCRIPT="status; exit" "$APP" >"$DATA/second.log" 2>&1 || true
echo "[e2e] second launch exited after $(( $(date +%s) - t0 )) s; its own script steps run: $(grep -c '^\[dev-script\]' "$DATA/second.log" || true)"
wait $FIRST
echo "-- first agent:"
only_agent_lines <"$DATA/first.log"

echo "== mock summary"
curl -s "$URL/_mock/summary"
echo
kill $MOCK; wait $MOCK 2>/dev/null || true
echo "== mock log"
cat "$LOG"
