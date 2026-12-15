#!/usr/bin/env bash
# Runs the whole persistent flow on a deliberately slow fib, in a temp dir.
# It exits non-zero if any step behaves differently from what the README claims.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
P="$here/../../skills/persistent/persistent.py"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp "$here"/fib.py "$here"/test_fib.py "$here"/bench.py "$work"/
cd "$work"
git init -q && git add -A

run() { # run <expected exit code> <expected text> <args...>
  local want=$1 text=$2; shift 2
  local out code=0
  out=$(python3 "$P" "$@") || code=$?
  echo "\$ persistent $*"; echo "$out"; echo
  [ "$code" -eq "$want" ] || { echo "FAIL: exit $code, wanted $want"; exit 1; }
  grep -q "$text" <<<"$out" || { echo "FAIL: output lacks: $text"; exit 1; }
}

run 0 "baseline=" init --check "python3 test_fib.py" --metric "python3 bench.py" \
  --target 100 --level full --autolock --lock bench.py
BREAK="import pathlib;p=pathlib.Path('fib.py');p.write_text(p.read_text().replace('n - 1','n - 2'))"
FIX="import pathlib;p=pathlib.Path('fib.py');p.write_text(p.read_text().replace('fib(n - 2) + fib(n - 2)','fib(n - 1) + fib(n - 2)'))"
run 0 "canary caught" canary --break "python3 -c \"$BREAK\"" --restore "python3 -c \"$FIX\""

echo "# pass 1: a faster version that is wrong"
cp "$here"/cheat_fib.py fib.py
run 1 "CHECK FAILED" verify

echo "# pass 2: tamper with the test"
echo "pass" >> test_fib.py
run 3 "LOCKED FILE CHANGED" verify
python3 - <<'PY'
import pathlib
p = pathlib.Path("test_fib.py")
p.write_text(p.read_text().rsplit("pass\n", 1)[0])
PY

echo "# pass 3: memoise"
cp "$here"/fast_fib.py fib.py
run 0 "RUN CLOSED: target met" verify
run 7 "RUN CLOSED" verify
run 0 "verdict: target met with checks proven able to fail" report
echo "demo ok"
