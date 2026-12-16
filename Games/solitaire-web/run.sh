#!/usr/bin/env bash
# Открыть веб-версию пасьянса «Косынка» в браузере по умолчанию.
set -e
cd "$(dirname "$0")"
exec xdg-open "index.html"
