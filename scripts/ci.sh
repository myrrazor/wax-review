#!/bin/sh
# Byte-compile, run the unittest suite with warnings shown, and require SECURITY.md.
set -eu
cd "$(dirname "$0")/.."

python3 -m compileall -q reviewrelay tests
PYTHONPATH=. python3 -W default -m unittest discover -v -s tests
if ! test -f SECURITY.md; then
  echo "SECURITY.md is missing" >&2
  exit 1
fi
