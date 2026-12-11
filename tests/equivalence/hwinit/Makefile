# SPDX-License-Identifier: GPL-2.0-or-later
#
# Hardware-init equivalence test; the work is done by run.sh.

.PHONY: all run rerun record clean help

all: run

help:
	@echo "make          build what is missing, compare (run.sh)"
	@echo "make rerun    compare again with the existing builds (run.sh --no-build)"
	@echo "make record   as make, and keep the report in report/ (run.sh --record)"
	@echo "make clean    remove the build directory (\$$HWINIT_WORK)"

run:
	./run.sh

rerun:
	./run.sh --no-build

record:
	./run.sh --record

clean:
	rm -rf "$${HWINIT_WORK:-../../../build/equivalence-hwinit}"
