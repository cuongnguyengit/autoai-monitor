#!/usr/bin/env bash
set -euo pipefail
umask 022
cd -- "$(dirname -- "$0")/.."

version=$(sed -nE 's/^__version__[[:space:]]*=[[:space:]]*"([^"]+)"[[:space:]]*$/\1/p' sessionmap/__init__.py)
dpkg --validate-version "$version"

mkdir -p dist
stage=$(mktemp -d dist/.deb.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
trap 'exit 1' HUP INT TERM
pkg="$stage/pkg"
lib="$pkg/usr/lib/autoai-monitor"
install -d -m 0755 "$pkg/DEBIAN" "$pkg/usr/bin" "$lib/sessionmap"

cat > "$pkg/DEBIAN/control" <<EOF
Package: autoai-monitor
Version: $version
Architecture: all
Maintainer: AutoAI Monitor <45245565+cuongnguyengit@users.noreply.github.com>
Depends: python3 (>= 3.11)
Homepage: https://github.com/cuongnguyengit/autoai-monitor
Description: Local session dashboard for Codex and Claude Code
 Explore agent calls, token usage and execution times from local session logs.
EOF

install -m 0644 run_monitor.py "$lib/"
for source in sessionmap/*.py; do
    case "$source" in sessionmap/test_*.py|sessionmap/*_test.py|sessionmap/tests.py) continue ;; esac
    install -m 0644 "$source" "$lib/sessionmap/"
done
find sessionmap/web -type d \( -name '__pycache__' -o -name 'tests' -o -name '.*' \) -prune -o \
    -type f ! -name '*.py[co]' ! -name '.*' -print0 |
    while IFS= read -r -d '' source; do
        install -D -m 0644 "$source" "$lib/$source"
    done

cat > "$pkg/usr/bin/autoai-monitor" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 -I -S -X utf8 /usr/lib/autoai-monitor/run_monitor.py "$@"
EOF
chmod 0755 "$pkg/usr/bin/autoai-monitor"

dpkg-deb --root-owner-group --build "$pkg" "$stage/autoai-monitor.deb"
mv -f -- "$stage/autoai-monitor.deb" dist/autoai-monitor.deb
