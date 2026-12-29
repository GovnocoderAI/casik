#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
exec "${CASIK_PYTHON:-python3}" "$root/scripts/manage.py" install "$@"
