#!/usr/bin/env bash
# Deterministically derives Android versionName/versionCode from a v-prefixed
# semver tag (for example v1.2.3 -> version_name=1.2.3, version_code=10203).
set -euo pipefail

tag="${1:-}"
pattern='^v([0-9]+)\.([0-9]+)\.([0-9]+)([-+][0-9A-Za-z.-]+)?$'

if [[ ! "$tag" =~ $pattern ]]; then
    echo "Ошибка: тег '$tag' должен иметь вид vMAJOR.MINOR.PATCH (например, v1.2.3)" >&2
    exit 1
fi

major=$((10#${BASH_REMATCH[1]}))
minor=$((10#${BASH_REMATCH[2]}))
patch=$((10#${BASH_REMATCH[3]}))

if (( minor > 99 || patch > 99 )); then
    echo "Ошибка: minor и patch в теге '$tag' должны быть не больше 99" >&2
    exit 1
fi

version_code=$((major * 10000 + minor * 100 + patch))
if (( version_code < 1 || version_code > 2100000000 )); then
    echo "Ошибка: versionCode $version_code для тега '$tag' вне допустимого диапазона Android" >&2
    exit 1
fi

printf 'version_name=%s\n' "${tag#v}"
printf 'version_code=%s\n' "$version_code"
