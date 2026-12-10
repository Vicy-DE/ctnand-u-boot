# SPDX-License-Identifier: GPL-2.0-or-later
#
# Shortcuts; the work is done by fetch.sh, build.sh and tests/run-all.sh.

.PHONY: all fetch build test clean distclean help

all: build

help:
	@echo "make fetch      download the pinned inputs into dl/ (inputs.lock)"
	@echo "make build      fetch the build inputs + build the board variants into out/ (./build.sh --help)"
	@echo "make test       fetch + build everything + all off-hardware tests (tests/run-all.sh --help)"
	@echo "make clean      remove build/, out/ and tests/work/"
	@echo "make distclean  clean + remove dl/"

fetch:
	./fetch.sh

build:
	./fetch.sh build
	./build.sh

test: fetch
	tests/run-all.sh

clean:
	rm -rf build out tests/work

distclean: clean
	rm -rf dl
