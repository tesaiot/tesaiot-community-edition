#!/usr/bin/env bash
# Pipe safety: a reader that closes its pipe early makes the writer die with SIGPIPE
# (exit 141). Under `set -o pipefail` that failure becomes the failure of the whole
# pipeline, even though the reader found what it looked for. It depends on timing,
# so an install passes on a quiet machine and stops at "Vault PKI step 7/7" on a busy one.
#
#   1. lint   - no script that sets pipefail may close a pipe early (head, grep -q, ...)
#   2. timing - the real pipeline lines of init-vault-pki.sh, fed by a slow or large writer
#
# Usage: scripts/test-pipe-safety.sh [scripts-dir]   (default: this directory)
#        ROUNDS=50 scripts/test-pipe-safety.sh       (rounds of the timing test)
set -uo pipefail
DIR="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
ROUNDS="${ROUNDS:-5}"
FAIL=0
bad() { echo "FAIL  $*"; FAIL=$((FAIL + 1)); }
ok()  { echo "PASS  $*"; }

# ---- 1. lint --------------------------------------------------------------------------
n=0
for f in "${DIR}"/*.sh; do
  [ "$(basename "$f")" = "test-pipe-safety.sh" ] && continue
  grep -q 'pipefail' "$f" || continue
  # a pipe whose reader stops early: | head, | grep -q / -qE / -Eq, | sed -n ...q
  hits="$(grep -nE '\|[[:space:]]*(head([[:space:]]|$)|grep[[:space:]]+-[A-Za-z]*q|sed[[:space:]]+-n[^|]*q)' "$f" \
          | grep -vE '^[0-9]+:[[:space:]]*#' | grep -vE 'docker exec [^|]* (sh|bash) -c' || true)"
  if [ -n "${hits}" ]; then bad "$(basename "$f") closes a pipe early:"; echo "${hits}" | sed 's/^/        /'; n=$((n + 1)); fi
done
[ "$n" -eq 0 ] && ok "lint: no early-closing pipe in a pipefail script"

# ---- 2. timing ------------------------------------------------------------------------
PKI="${DIR}/init-vault-pki.sh"
# a writer that is slow, like docker exec -> vault on a busy host
slow_json() { printf '{\n  "pki-root/": {},\n  "pki-int/": {},\n  "secret/": {},\n  "approle/": {},\n'
              for i in $(seq 1 40); do sleep 0.01; printf '  "k%s": "%0900d",\n' "$i" 0; done; printf '  "z": 0\n}\n'; }
# a chain bigger than a pipe buffer (64 KiB), so the writer is still writing when the reader leaves
big_chain() { printf '%s\n%s\n' "-----BEGIN CERTIFICATE-----" "MIIFirstLine"
              for i in $(seq 1 150); do printf '%0900d\n' 0; done; printf '%s\n' "-----END CERTIFICATE-----"; }

mapfile -t PIPES < <(grep -E '^[[:space:]]*if ! vault_x .*\| grep' "$PKI" | sed -E 's/^[[:space:]]*if ! //; s/; then$//')
FPR_LINE="$(grep -E 'FPR="\$\(printf' "$PKI" | sed -E 's/^[[:space:]]*//; s/[[:space:]]+#.*$//')"
if [ "${#PIPES[@]}" -ge 4 ]; then ok "found ${#PIPES[@]} 'vault_x | grep' pipelines in init-vault-pki.sh"
else bad "expected 4 'vault_x | grep' pipelines in init-vault-pki.sh, found ${#PIPES[@]}"; fi
if [ -n "${FPR_LINE}" ]; then ok "found the CA chain marker line"; else bad "CA chain marker line not found"; fi

bad_a=0; bad_b=0
for r in $(seq 1 "${ROUNDS}"); do
  out="$(
    set -euo pipefail
    vault_x() { slow_json; }
    export TOK=x   # read by the pipelines below, which are run with eval
    for p in "${PIPES[@]}"; do
      if ! eval "${p}"; then echo "pipeline said no: ${p}"; exit 1; fi
    done
  )" 2>&1 || { bad_a=$((bad_a + 1)); [ "${bad_a}" -le 1 ] && echo "      round ${r}: ${out}"; }
  out="$(
    set -euo pipefail
    # shellcheck disable=SC2034  # read by the marker line below, which is run with eval (not exported: it is bigger than a pipe)
    VAULT_CHAIN="$(big_chain)"
    eval "${FPR_LINE}" || { echo "marker pipeline failed rc=$?"; exit 1; }
    [ "${FPR}" = "MIIFirstLine" ] || { echo "marker is '${FPR}'"; exit 1; }
  )" 2>&1 || { rc=$?; bad_b=$((bad_b + 1)); [ "${bad_b}" -le 1 ] && echo "      round ${r}: CA chain marker: rc=${rc} ${out}"; }
done
if [ "${bad_a}" -eq 0 ]; then ok "timing: ${ROUNDS} rounds, the 4 'vault_x | grep' pipelines answer right with a slow writer"
else bad "timing: ${bad_a} of ${ROUNDS} rounds, a 'vault_x | grep' pipeline answered wrong"; fi
if [ "${bad_b}" -eq 0 ]; then ok "timing: ${ROUNDS} rounds, the CA chain marker is right with a chain bigger than a pipe"
else bad "timing: ${bad_b} of ${ROUNDS} rounds, the CA chain marker line failed"; fi

echo "==> ${FAIL} failed"
[ "${FAIL}" -eq 0 ]
