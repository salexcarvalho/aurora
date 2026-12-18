#!/usr/bin/env bash
# Helper: usa o Node 20 local (~/.local/node) e roda npm com PATH limpo.
set -e
export PATH="$HOME/.local/node/bin:/usr/bin:/bin"
cd "$(dirname "$0")"
exec npm "$@"
