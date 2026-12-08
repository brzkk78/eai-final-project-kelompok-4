#!/bin/sh
set -e

python seed.py
exec python -m app.serve
