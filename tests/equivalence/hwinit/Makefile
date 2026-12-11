# SPDX-License-Identifier: GPL-2.0-or-later
#
# Hardware-init equivalence test; the work is done by run.sh.

.PHONY: all report rerun clean help

all: report

help:
	@echo "make         build what is missing, compare, write report/ (run.sh)"
	@echo "make rerun   compare again with the existing builds (run.sh --no-build)"
	@echo "make clean   remove the build directory (\$$HWINIT_WORK)"

report:
	./run.sh

rerun:
	./run.sh --no-build

clean:
	rm -rf "$${HWINIT_WORK:-../../../build/equivalence-hwinit}"
