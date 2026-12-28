#!/bin/sh
set -eu
cd /opt/af
exec python -B /tests/verify.py
