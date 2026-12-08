# ContractPack local development helpers
#
# Layout:
#   workspace/input/   — drop source documents here
#   workspace/output/  — all run / dashboard artifacts (subdirs per job)
#
# Quick start:
#   make install
#   make workspace-init
#   make dashboard
#
# Opens http://127.0.0.1:8765/dashboard.html by default.

PYTHON      ?= python3
PIP         ?= $(PYTHON) -m pip
WORKSPACE   ?= workspace
INPUT       ?= $(WORKSPACE)/input
OUTPUT      ?= $(WORKSPACE)/output
OUT         ?= $(OUTPUT)/dashboard
HOST        ?= 127.0.0.1
PORT        ?= 8765
PROFILE     ?=
OPEN        ?= 1
DOC         ?= $(INPUT)/sample.docx

.PHONY: help install install-dev workspace-init dashboard ui serve pack run-sample test lint clean

help:
	@echo "ContractPack Makefile"
	@echo ""
	@echo "  make install          editable install (core)"
	@echo "  make install-dev      editable install + pytest/ruff"
	@echo "  make workspace-init   one-time/local setup: mkdir input+output, copy sample docs"
	@echo "  make dashboard        start observe UI at /dashboard.html (opens browser)"
	@echo "  make pack             CLI pack DOC → OUT (PROFILE optional)"
	@echo "  make run-sample       pack sample.docx into workspace/output/sample"
	@echo "  make test             run pytest"
	@echo "  make lint             run ruff check"
	@echo "  make clean            wipe workspace/output + caches"
	@echo ""
	@echo "Layout:"
	@echo "  $(INPUT)/   input documents"
	@echo "  $(OUTPUT)/  run outputs (dashboard, qwen_docx, …)"
	@echo ""
	@echo "Variables:"
	@echo "  WORKSPACE=$(WORKSPACE)  INPUT=$(INPUT)  OUTPUT=$(OUTPUT)"
	@echo "  OUT=$(OUT)  DOC=$(DOC)  HOST=$(HOST)  PORT=$(PORT)  PROFILE=$(PROFILE)  OPEN=$(OPEN)"
	@echo ""
	@echo "Examples:"
	@echo "  make dashboard"
	@echo "  make dashboard OUT=$(OUTPUT)/qwen_docx"
	@echo "  make pack DOC=$(INPUT)/sample.docx OUT=$(OUTPUT)/sample PROFILE=qwen"
	@echo "  make dashboard OPEN=0"

install:
	$(PIP) install -e .

install-dev:
	$(PIP) install -e ".[dev]"

workspace-init:
	@mkdir -p "$(INPUT)" "$(OUTPUT)"
	@touch "$(INPUT)/.gitkeep" "$(OUTPUT)/.gitkeep"
	@cp -n tests/fixtures/sample.docx "$(INPUT)/" 2>/dev/null || true
	@cp -n tests/fixtures/sample_text.pdf "$(INPUT)/" 2>/dev/null || true
	@cp -n docs/examples/*.docx docs/examples/*.pdf "$(INPUT)/" 2>/dev/null || true
	@echo "workspace ready:"
	@echo "  input:  $(CURDIR)/$(INPUT)"
	@echo "  output: $(CURDIR)/$(OUTPUT)"

dashboard ui serve: install workspace-init
	@mkdir -p "$(OUT)"
	@echo "Starting ContractPack dashboard → http://$(HOST):$(PORT)/dashboard.html"
	@echo "Input:  $(CURDIR)/$(INPUT)"
	@echo "Output: $(CURDIR)/$(OUT)"
ifeq ($(OPEN),0)
	contractpack observe ui --out "$(OUT)" --host "$(HOST)" --port "$(PORT)" --no-open
else
	contractpack observe ui --out "$(OUT)" --host "$(HOST)" --port "$(PORT)" --open
endif

pack: install workspace-init
	@mkdir -p "$(OUT)"
	@test -f "$(DOC)" || (echo "missing DOC=$(DOC); run make workspace-init" && exit 1)
ifeq ($(PROFILE),)
	contractpack run "$(DOC)" --out "$(OUT)" --units
else
	contractpack --profile "$(PROFILE)" run "$(DOC)" --out "$(OUT)" --units
endif

run-sample:
	@$(MAKE) pack DOC="$(INPUT)/sample.docx" OUT="$(OUTPUT)/sample"

test:
	$(PYTHON) -m pytest

lint:
	$(PYTHON) -m ruff check src tests

clean:
	rm -rf "$(OUTPUT)" .pytest_cache .ruff_cache
	mkdir -p "$(OUTPUT)"
	touch "$(OUTPUT)/.gitkeep"
	find . -type d -name '__pycache__' -not -path './.git/*' -prune -exec rm -rf {} +
