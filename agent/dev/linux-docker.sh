#!/usr/bin/env bash
# Build and run the mDesk agent on Ubuntu 24.04 in Docker (X11 via Xvfb + openbox).
#
#   dev/linux-docker.sh image             build the image (once)
#   dev/linux-docker.sh up                start the container (agent/ mounted at /src)
#   dev/linux-docker.sh build             cargo test, debug build, .deb bundle (inside)
#   dev/linux-docker.sh x                 start Xvfb :99, openbox, xterm + xclock, fake input
#   dev/linux-docker.sh agent "<steps>"   run the debug agent with MDESK_DEV_SCRIPT=<steps>;
#                                         "@CODE@" is replaced inside the container with the
#                                         contents of $MDESK_CODE_FILE (never printed)
#   dev/linux-docker.sh shell             interactive shell
#   dev/linux-docker.sh down              remove the container (volumes keep the caches)
#
# Extra env for `agent`: AGENT_ENV="XDG_SESSION_TYPE=wayland" etc.
# Caches live in named volumes: mdesk-agent-cargo, mdesk-agent-target, mdesk-agent-node.
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE=mdesk-agent-ubuntu:24.04
NAME=mdesk-agent-linux

case "${1:-}" in
  image)
    docker build -t "$IMAGE" dev/docker
    ;;
  up)
    docker rm -f "$NAME" >/dev/null 2>&1 || true
    docker run -d --name "$NAME" \
      --add-host host.docker.internal:host-gateway \
      -v "$PWD":/src \
      -v mdesk-agent-cargo:/root/.cargo/registry \
      -v mdesk-agent-target:/target \
      -v mdesk-agent-node:/src/node_modules \
      "$IMAGE" sleep infinity >/dev/null
    echo "container $NAME up"
    ;;
  build)
    docker exec "$NAME" bash -lc '
      set -euo pipefail
      cd /src/src-tauri
      cargo test --locked 2>&1 | tail -25
      cargo build --locked --features custom-protocol 2>&1 | tail -3
      cd /src && npm ci --no-audit --no-fund >/dev/null
      npx tauri build --debug --bundles deb 2>&1 | tail -4
      ls -la /target/debug/bundle/deb/'
    ;;
  x)
    docker exec -d "$NAME" bash -c 'Xvfb :99 -screen 0 1600x900x24 -nolisten tcp >/tmp/xvfb.log 2>&1'
    sleep 2
    docker exec -d -e DISPLAY=:99 "$NAME" bash -c 'openbox >/tmp/openbox.log 2>&1'
    sleep 1
    docker exec -d -e DISPLAY=:99 "$NAME" xclock -geometry 300x300+900+100
    sleep 1
    docker exec -d -e DISPLAY=:99 "$NAME" xterm -geometry 100x30+50+50 -T "mDesk test terminal" \
      -e bash -c 'while true; do date; sleep 5; done'
    # Fake input every 10 s (keeps the X idle counter low) and switch the active window
    # between xterm and xclock every 45 s.
    docker exec -d -e DISPLAY=:99 "$NAME" bash -c '
      i=0
      while true; do
        xdotool mousemove_relative --sync 3 3 || true
        sleep 10; i=$((i+1))
        if [ $((i % 9)) -eq 4 ]; then xdotool search --class XClock windowactivate 2>/dev/null || true; fi
        if [ $((i % 9)) -eq 8 ]; then xdotool search --class XTerm windowactivate 2>/dev/null || true; fi
      done'
    sleep 1
    docker exec -e DISPLAY=:99 "$NAME" bash -c 'xprop -root _NET_ACTIVE_WINDOW; xdpyinfo | grep -E "dimensions|SCREEN-SAVER|RANDR" | head -5'
    ;;
  agent)
    STEPS=${2:?steps}
    if [ -n "${MDESK_CODE_FILE:-}" ]; then
      docker exec -i "$NAME" bash -c 'umask 077; cat > /tmp/mdesk-code' < "$MDESK_CODE_FILE"
    fi
    docker exec -i -e DISPLAY=:99 -e STEPS="$STEPS" -e AGENT_ENV="${AGENT_ENV:-}" "$NAME" bash -c '
      set -euo pipefail
      code=$(cat /tmp/mdesk-code 2>/dev/null || true)
      steps=${STEPS//@CODE@/$code}
      env MDESK_DEV=1 MDESK_DATA_DIR=/tmp/mdesk-data NO_AT_BRIDGE=1 WEBKIT_DISABLE_COMPOSITING_MODE=1 \
        $AGENT_ENV MDESK_DEV_SCRIPT="$steps" \
        dbus-run-session -- /target/debug/mdesk-agent 2>&1 | grep -E "^\[(dev-script|mdesk)\]" || true'
    ;;
  shell)
    docker exec -it -e DISPLAY=:99 "$NAME" bash
    ;;
  down)
    docker rm -f "$NAME"
    ;;
  *)
    sed -n '2,20p' "$0"
    exit 1
    ;;
esac
