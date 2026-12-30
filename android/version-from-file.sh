#!/usr/bin/env bash
# Reads versionName from android/version.properties and derives
# version_name/version_code via version-from-tag.sh.
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
file="${1:-"$script_dir/version.properties"}"

if [[ ! -f "$file" ]]; then
    echo "Ошибка: файл версии не найден: $file" >&2
    exit 1
fi

version_name="$(
    sed -n 's/^[[:space:]]*versionName[[:space:]]*=[[:space:]]*//p' "$file" \
        | tail -n 1 \
        | tr -d '\r' \
        | sed 's/[[:space:]]*$//'
)"

if [[ -z "$version_name" ]]; then
    echo "Ошибка: в файле $file не задан versionName" >&2
    exit 1
fi

bash "$script_dir/version-from-tag.sh" "v${version_name#v}"
