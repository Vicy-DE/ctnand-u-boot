#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Build the NFC model with the drivers' own code and run every on-flash
# format comparison; prints PASS / DIFFERENT-BUT-FUNCTIONAL / FAIL / INFO
# per item and writes results/summary.md and results/details.txt.
# Exit status: 1 if any item is FAIL. Inputs: see the Makefile variables.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
make -s build
exec python3 py/run_tests.py "$@"
