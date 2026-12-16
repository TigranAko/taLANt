#!/usr/bin/env bash
# Запуск пасьянса «Косынка».
set -e
cd "$(dirname "$0")"
exec python3 solitaire.py
