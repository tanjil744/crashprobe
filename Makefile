CC ?= cc
CFLAGS ?= -O2 -g -std=c11 -Wall -Wextra -Werror -pedantic
LDLIBS = -pthread

.PHONY: all test demo scan benchmark suite serve clean
all: build/crashprobe

build/crashprobe: src/crashprobe.c
	mkdir -p build
	$(CC) $(CFLAGS) $< -o $@ $(LDLIBS)

test: all
	python3 -m unittest discover -s tests -v

demo: all
	python3 tools/experiment.py demo

scan: all
	python3 tools/experiment.py scan

benchmark: all
	python3 tools/experiment.py benchmark

suite: all
	python3 tools/lab.py suite

serve: all
	python3 tools/server.py

clean:
	rm -f build/crashprobe
