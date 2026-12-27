PYTHON ?= python3
BASE ?= main
CANDIDATE ?= HEAD
TIER ?=
LIMIT ?=
PANEL_ARGS = $(if $(TIER),--tier "$$TIER") $(if $(LIMIT),--limit "$$LIMIT")
OUT ?= build/comparison$(if $(TIER),-$(TIER))
ZIP ?= build/submission.zip
HISTORY_OUT ?= build/history
SIDE ?= candidate
export HISTORY_OUT REVISION REPORT SIDE
RUNNER ?= hack-af-runner:rc1
SCORER ?= hack-af-scorer:rc1
export BASE CANDIDATE TIER LIMIT OUT ZIP RUNNER SCORER
export PYTHONDONTWRITEBYTECODE = 1

.PHONY: check test kit data images setup compare review package verify-v0 history record

check:
	$(PYTHON) -IB tools/rules.py
	cd benchmark && $(PYTHON) -B -m evaluator audit --submission ../submission

test:
	$(PYTHON) -B -m unittest discover -s tests -v

verify-v0: kit check
	$(PYTHON) -IB tools/verify_v0.py

kit:
	sha256sum -c --quiet benchmark.sha256

data: kit
	$(PYTHON) -B benchmark/install_dev.py build/dev

images: kit
	docker build --platform linux/amd64 -t "$$RUNNER" benchmark/runner
	docker build --platform linux/amd64 --target scorer -t "$$SCORER" benchmark

setup: data images

review:
	$(PYTHON) -IB tools/compare.py --check-only --base "$$BASE" --candidate "$$CANDIDATE" --out "$$OUT"

compare: kit
	$(PYTHON) -IB tools/compare.py --base "$$BASE" --candidate "$$CANDIDATE" $(PANEL_ARGS) \
	  --out "$$OUT" --runner-image "$$RUNNER" --scorer-image "$$SCORER"

package: check
	PYTHONPATH=benchmark $(PYTHON) -PB -m evaluator.package pack --submission submission --out "$$ZIP"

history: kit
	$(PYTHON) -IB tools/history.py build --out "$$HISTORY_OUT"

record: kit
	$(PYTHON) -IB tools/history.py record --revision "$${REVISION:?Supply REVISION}" \
	  --report "$${REPORT:?Supply REPORT pointing to comparison.json}" --side "$$SIDE"
