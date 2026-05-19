# PolyScalper — HL process layout for run_hl.py (sourced by start.sh / start_hl.sh).
# Requires: PROJECT_ROOT set to repo root.
#
# Resolution order:
#   1. POLYSCALPER_HL_STACK env (decomposed|unified|monolith|legacy)
#   2. First line of .hl/stack_mode (same tokens; .hl/ is gitignored)
#   3. Default: decomposed
#
# "decomposed" / "unified" → --fully-decomposed (pipeline + hl_ta + hl_risk + hl_executor)
# "monolith" / "legacy"    → no extra flags (legacy single-process HLTradingAgent)

polyscalper_hl_stack_mode_resolve() {
  local mode="${POLYSCALPER_HL_STACK:-}"
  if [[ -z "$mode" && -n "${PROJECT_ROOT:-}" && -f "$PROJECT_ROOT/.hl/stack_mode" ]]; then
    mode="$(head -1 "$PROJECT_ROOT/.hl/stack_mode" 2>/dev/null | tr -d '[:space:]')"
  fi
  if [[ -z "$mode" ]]; then
    mode="decomposed"
  fi
  echo "$mode" | tr '[:upper:]' '[:lower:]'
}

# Prints one optional flag for run_hl.py (or empty). Returns non-zero if mode invalid.
polyscalper_hl_stack_run_extra_args() {
  local m
  m="$(polyscalper_hl_stack_mode_resolve)"
  case "$m" in
    decomposed|unified) printf '%s' "--fully-decomposed" ;;
    monolith|legacy) printf '%s' "" ;;
    *)
      echo "polyscalper: invalid HL stack mode '$m' (use decomposed, unified, monolith, or legacy)" >&2
      echo "polyscalper: fix: export POLYSCALPER_HL_STACK=decomposed   or   ./scripts/hl-stack set decomposed" >&2
      return 1
      ;;
  esac
}
