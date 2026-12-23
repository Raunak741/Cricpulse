#!/usr/bin/env sh
# Every test file, each with its own server on its own port and database, JOBS at a time.
# With COVERAGE=1 it also says how much of the server the tests have run, and fails below COVERAGE_MIN percent.
cd "$(dirname "$0")" || exit 1
PY=.venv/Scripts/python; [ -x "$PY" ] || PY=.venv/bin/python; [ -x "$PY" ] || PY=python
run="-m pytest"; [ -n "$COVERAGE" ] && { run="-m coverage run -m pytest"; "$PY" -m coverage erase; }
out=$(mktemp -d); status=0; export PY run out
ls -S tests/test_*.py | xargs -P "${JOBS:-6}" -I{} sh -c '
  n=$(basename "$1" .py); $PY $run "$1" -p no:cacheprovider --tb=short >"$out/$n" 2>&1; echo $? >"$out/$n.code"' _ {}
for f in tests/test_*.py; do
  n=$(basename "$f" .py)
  echo "== $n"; tail -n "${LINES_SHOWN:-45}" "$out/$n"
  [ "$(cat "$out/$n.code")" = 0 ] && continue
  status=1
  # On GitHub, put the failure on the summary page, where it can be read without digging through the log.
  [ -n "$GITHUB_ACTIONS" ] && echo "::error title=$n::$(tail -c 2500 "$out/$n" | sed 's/%/%25/g' | awk '{printf "%s%%0A", $0}')"
done
rm -rf "$out"
if [ -n "$COVERAGE" ]; then
  "$PY" -m coverage combine -q; "$PY" -m coverage report --fail-under="${COVERAGE_MIN:-0}" || status=1
  [ -n "$GITHUB_ACTIONS" ] && echo "::notice title=Test coverage::$("$PY" -m coverage report --format=total)% of the server's lines and branches are run by the tests"
fi
exit $status
