#!/bin/sh
set -eu
[ "$#" -gt 0 ] || set -- serve
exec python3 "$(dirname "$0")/companion/tools/companion.py" "$@"
