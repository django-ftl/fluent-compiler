#!/bin/sh

set -x

uv run --locked pytest || exit 1


umask 000
rm -rf build dist
git ls-tree --full-tree --name-only -r HEAD | xargs chmod ugo+r
find src docs tests -type d -exec chmod ugo+rx {} +

uv build --sdist --wheel || exit 1
VERSION=$(uv run --locked python -c \
  'from importlib.metadata import version; print(version("fluent-compiler"))') \
  || exit 1
uv publish  || exit 1

git tag "v${VERSION}" || exit 1
git push || exit 1
git push --tags || exit 1
