#!/bin/sh
set -eu

if command -v harbor-check-pro >/dev/null 2>&1; then
    exec harbor-check-pro validate
fi

python3 recovery_log.py error missing-command
echo "validate.sh: harbor-check-pro is unavailable" >&2
exit 127

