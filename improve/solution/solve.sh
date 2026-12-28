#!/bin/sh
set -eu
cd /app/repo
printf '%s\n' 'Oracle transfer check. Unchanged baseline. No improvement claimed.' > proposal.md
printf '%s\n' '{"control":"unchanged baseline"}' > experiments.json
printf '%s\n' '{"change":"none","expected_delta":0}' > ablation.json
exec python -B /opt/af/finish.py
