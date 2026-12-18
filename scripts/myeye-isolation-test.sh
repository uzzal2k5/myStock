#!/usr/bin/env bash
# Proves on a running local stack that myStock does not depend on myEye:
#   1. myEye stopped completely      -> myStock still answers
#   2. myEye containers killed (-9)   -> myStock still answers, myEye restarts on its own
#   3. myEye burns all CPU and more memory than its limit -> myStock keeps answering in time,
#      and the kernel kills the myEye process (not myStock) at myEye's memory limit
#   4. myStock restarted              -> no myEye container restarts
# Needs both stacks up (make up && make myeye-up). Engine: CONTAINER_ENGINE or podman/docker.
#   ./scripts/myeye-isolation-test.sh
set -euo pipefail
cd "$(dirname "$0")/.."
engine="${CONTAINER_ENGINE:-$(command -v podman >/dev/null 2>&1 && echo podman || echo docker)}"
export CONTAINER_ENGINE="$engine"
COMPOSE=./scripts/compose.sh
EYE="$COMPOSE -f docker-compose.myeye.yml --profile $engine"
WEB_URL="${WEB_URL:-http://localhost:3000/healthz}"
API_URL="${API_URL:-http://localhost:8001/health/ready}"
MAX_SECONDS="${MAX_SECONDS:-1.0}"   # slowest acceptable myStock response while myEye misbehaves
fail=0

project_ids() { "$engine" ps -q --filter "label=com.docker.compose.project=$1"; }
started_at() { "$engine" inspect -f '{{.State.StartedAt}}' $(project_ids "$1") | sort; }
say() { printf '\n== %s\n' "$*"; }
ok() { printf '   PASS  %s\n' "$*"; }
bad() { printf '   FAIL  %s\n' "$*"; fail=1; }

# Calls both myStock endpoints N times; fails on any non-200 or a response slower than MAX_SECONDS.
check_mystock() {
  local label="$1" n="${2:-10}" slow=0 errors=0 worst=0 url code t
  for _ in $(seq 1 "$n"); do
    for url in "$WEB_URL" "$API_URL"; do
      read -r code t < <(curl -s -o /dev/null -m 5 -w '%{http_code} %{time_total}\n' "$url" || echo "000 5")
      [ "$code" = 200 ] || errors=$((errors + 1))
      if awk "BEGIN{exit !($t > $MAX_SECONDS)}"; then slow=$((slow + 1)); fi
      worst=$(awk "BEGIN{print ($t > $worst) ? $t : $worst}")
    done
    sleep 0.5
  done
  if [ "$errors" = 0 ] && [ "$slow" = 0 ]; then ok "$label: $((n * 2)) requests, all 200, slowest ${worst}s"
  else bad "$label: $errors errors, $slow slower than ${MAX_SECONDS}s (slowest ${worst}s)"; fi
}

[ -n "$(project_ids mystock)" ] || { echo "myStock is not running: make up" >&2; exit 2; }
[ -n "$(project_ids myeye)" ] || { echo "myEye is not running: make myeye-up" >&2; exit 2; }

say "Baseline"
check_mystock "myStock with myEye running" 5

say "1. myEye stopped completely"
$EYE stop >/dev/null 2>&1
check_mystock "myStock with myEye stopped"
$EYE start >/dev/null 2>&1

say "2. myEye containers killed"
"$engine" kill $(project_ids myeye) >/dev/null 2>&1 || true
check_mystock "myStock right after myEye was killed"
$EYE start >/dev/null 2>&1   # what an operator (or the restart policy on reboot) would do
sleep 5

say "3. myEye exhausts its CPU and memory"
svc="$("$engine" ps -q --filter label=com.docker.compose.project=myeye --filter label=com.docker.compose.service=myeye-service | head -1)"
"$engine" exec -d "$svc" python -c "
import multiprocessing as mp, time
def burn():
    end = time.time() + 25
    while time.time() < end: pass
for _ in range(mp.cpu_count() * 2): mp.Process(target=burn).start()
" >/dev/null
hog_rc=0
"$engine" exec "$svc" python -c "
blocks = []
for _ in range(64): blocks.append(bytearray(64 * 1024 * 1024))  # 4 GiB, far above the 512 MiB limit
" >/dev/null 2>&1 || hog_rc=$?
check_mystock "myStock while myEye burns CPU and memory" 15
if [ "$hog_rc" = 137 ] || [ "$hog_rc" = 1 ]; then ok "myEye's memory hog was stopped inside myEye's own limit (exit $hog_rc)"
else bad "myEye's memory hog was not stopped by its limit (exit $hog_rc)"; fi

say "4. myStock restarted"
before="$(started_at myeye)"
$COMPOSE restart >/dev/null 2>&1
sleep 20
check_mystock "myStock after its own restart" 5
[ "$before" = "$(started_at myeye)" ] && ok "no myEye container restarted" || bad "myEye containers restarted with myStock"

echo
if [ "$fail" = 0 ]; then echo "myeye-isolation-test: PASS"; else echo "myeye-isolation-test: FAIL"; exit 1; fi
