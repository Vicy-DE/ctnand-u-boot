# SPDX-License-Identifier: GPL-2.0-or-later
#
# Shortcuts; the work is done by fetch.sh, build.sh and the scripts in tests/.

.PHONY: all fetch build test equivalence rig tiny clean distclean help

# the address that tiny.scr pings: the bench PC (placeholder: TEST-NET-1)
BEACON_IP ?= 192.0.2.1

all: build

help:
	@echo "make fetch        download the pinned inputs into dl/ (inputs.lock)"
	@echo "make build        fetch the build inputs + build the board variants into out/ (./build.sh --help)"
	@echo "make test         fetch + build everything + all off-hardware tests (tests/run-all.sh --help)"
	@echo "make equivalence  fetch + build ctnand + the two equivalence tests only (tests/equivalence/README.md)"
	@echo "make rig          fetch and build the QEMU rig of the linux-ubifs test (tests/linux-ubifs/get-rig.sh --help)"
	@echo "make tiny BEACON_IP=<PC-IP>   out/tiny.scr, the FEL test script of LED-CODES.md, pinging <PC-IP>"
	@echo "make clean        remove build/, out/ and tests/work/"
	@echo "make distclean    clean + remove dl/"

fetch:
	./fetch.sh

build:
	./fetch.sh build
	./build.sh

test: fetch
	tests/run-all.sh

equivalence: fetch
	./build.sh ctnand
	tests/equivalence/run.sh

rig:
	tests/linux-ubifs/get-rig.sh

tiny:
	mkdir -p out
	tests/bench/mk-tiny.sh $(BEACON_IP) out/tiny.scr

clean:
	rm -rf build out tests/work

distclean: clean
	rm -rf dl
