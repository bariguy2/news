#!/usr/bin/env bash

set -euo pipefail

if [[ $# -eq 1 && ( "$1" == '--help' || "$1" == '-h' ) ]]; then
    cat <<'HELP'
Usage: ./scripts/setup-supabase-codex.sh

Register the Supabase MCP server in Codex and install the Supabase plugin/skills.
Requires Bash, Codex CLI, Node.js/npm (npx), and an internet connection.
Run interactively: complete any sign-in and plugin installation prompts,
selecting Codex if asked. Restart Codex after both commands finish.
HELP
    exit 0
fi

if [[ $# -ne 0 ]]; then
    printf 'Unexpected arguments. Use --help for usage.\n' >&2
    exit 2
fi

for prerequisite in codex node npx; do
    if ! command -v "$prerequisite" >/dev/null 2>&1; then
        printf 'Missing required command: %s. Install Codex CLI and Node.js/npm, then retry.\n' "$prerequisite" >&2
        exit 1
    fi
done

printf 'Registering Supabase MCP in Codex. Complete sign-in if prompted.\n'
codex mcp add supabase --url "https://mcp.supabase.com/mcp?features=docs%2Caccount%2Cdatabase%2Cdebugging%2Cdevelopment%2Cfunctions%2Cbranching%2Cstorage"

printf '\nInstalling the Supabase plugin and skills. Select Codex if prompted.\n'
npx plugins add supabase-community/supabase-plugin

cat <<'NEXT'

Both setup commands completed.
Fully quit and reopen Codex to load the MCP tools and skills.
Then run `codex mcp list` to check registration, and ask Codex to list your
Supabase projects using MCP to verify authentication and access.
NEXT
