#!/usr/bin/env bash
# The same gate CI runs, in the same order. Run this before every push.
#   scripts/check.sh            # all four steps
#   scripts/check.sh --no-tests # skip pytest
set -euo pipefail
cd "$(dirname "$0")/.."

run_tests=1
case "${1:-}" in
	--no-tests) run_tests=0 ;;
	"") ;;
	*)
		echo "usage: $0 [--no-tests]" >&2
		exit 2
		;;
esac

step() {
	printf '\n\033[1m==> %s\033[0m\n' "$*"
}

step "ruff check"
uv run ruff check src tests web

step "ruff format --check"
uv run ruff format --check src tests web

step "mypy"
uv run mypy src tests web

if [ "$run_tests" -eq 1 ]; then
	step "pytest"
	uv run pytest
fi

printf '\n\033[32mAll checks passed.\033[0m\n'
