PYTHON ?= python3
BASE ?= origin/dev
CANDIDATE ?= HEAD
TIER ?=
LIMIT ?=
PANEL_ARGS = $(if $(TIER),--tier "$$TIER") $(if $(LIMIT),--limit "$$LIMIT")
OUT ?= build/comparison$(if $(TIER),-$(TIER))
ZIP ?= build/submission.zip
MAIN ?= main
MILESTONE_OUT ?= build/milestone
HISTORY_OUT ?= build/history
SIDE ?= candidate
export HISTORY_OUT REVISION REPORT SIDE MAIN MILESTONE_OUT
RUNNER ?= hack-af-runner:rc1
SCORER ?= hack-af-scorer:rc1
export BASE CANDIDATE TIER LIMIT OUT ZIP RUNNER SCORER
export PYTHONDONTWRITEBYTECODE = 1

.PHONY: start check test kit data images setup compare review package milestone verify-v0 history leaderboard record

check:
	$(PYTHON) -IB tools/rules.py
	cd benchmark && $(PYTHON) -B -m evaluator audit --submission ../submission

test:
	$(PYTHON) -B -m unittest discover -s tests -v

# Offline orientation for a full, trusted clone. A changed predictor need
# not reproduce the original V0 fingerprint, so verify-v0 stays separate.
start: kit check test history
	@printf 'Open %s/history.html for the leaderboard and contribution history.\n' "$$HISTORY_OUT"

verify-v0: kit check
	$(PYTHON) -IB tools/verify_v0.py

kit:
	sha256sum -c --quiet benchmark.sha256

data: kit
	$(PYTHON) -B benchmark/install_dev.py build/dev

images: kit
	tar -C benchmark/runner -cf - Dockerfile entrypoint.py requirements.txt | docker build --platform linux/amd64 -t "$$RUNNER" -
	docker build --platform linux/amd64 --target scorer -t "$$SCORER" benchmark

setup: data images

review:
	$(PYTHON) -IB tools/compare.py --check-only --base "$$BASE" --candidate "$$CANDIDATE" --out "$$OUT"

compare: kit
	$(PYTHON) -IB tools/compare.py --base "$$BASE" --candidate "$$CANDIDATE" $(PANEL_ARGS) \
	  --out "$$OUT" --runner-image "$$RUNNER" --scorer-image "$$SCORER"

package: check
	PYTHONPATH=benchmark $(PYTHON) -PB -m evaluator.package pack --submission submission --out "$$ZIP"

milestone: kit
	$(PYTHON) -IB tools/milestone.py --main "$$MAIN" --revision "$${REVISION:?Supply a full commit ID or tag}" --out "$$MILESTONE_OUT"

history: kit
	$(PYTHON) -IB tools/history.py build --out "$$HISTORY_OUT"

leaderboard: history
	@cat "$$HISTORY_OUT/leaderboard.md"

record: kit
	$(PYTHON) -IB tools/history.py record --revision "$${REVISION:?Supply REVISION}" \
	  --report "$${REPORT:?Supply REPORT pointing to comparison.json}" --side "$$SIDE"
