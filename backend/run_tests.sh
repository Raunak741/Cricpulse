#!/usr/bin/env sh
# Each file starts its own server on its own port and database, so they can run side by side.
cd "$(dirname "$0")" || exit 1
PY=.venv/Scripts/python; [ -x "$PY" ] || PY=.venv/bin/python; [ -x "$PY" ] || PY=python
out=$(mktemp -d); status=0; pids=""
for f in tests/test_*.py; do n=$(basename "$f" .py); "$PY" -m pytest "$f" -p no:cacheprovider --tb=short >"$out/$n" 2>&1 & pids="$pids $!:$n"; done
for p in $pids; do
  wait "${p%%:*}"; code=$?; n=${p#*:}
  echo "== $n"; tail -n "${LINES_SHOWN:-45}" "$out/$n"
  [ $code = 0 ] && continue
  status=1
  # On GitHub, put the failure on the summary page, where it can be read without digging through the log.
  [ -n "$GITHUB_ACTIONS" ] && echo "::error title=$n::$(tail -c 2500 "$out/$n" | sed 's/%/%25/g' | awk '{printf "%s%%0A", $0}')"
done
rm -rf "$out"; exit $status
