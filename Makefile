CC ?= cc
CFLAGS ?= -O2 -g -std=c11 -Wall -Wextra -Werror -pedantic
LDLIBS = -pthread

.PHONY: all test demo scan benchmark clean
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

clean:
	rm -f build/crashprobe
