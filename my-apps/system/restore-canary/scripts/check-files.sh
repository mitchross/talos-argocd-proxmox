#!/bin/sh
set -eu
cd /data
count=0
for file in ./* ./.[!.]* ./..?*; do
    [ -e "$file" ] || [ -L "$file" ] || continue
    if [ "$file" = ./lost+found ] && [ -d "$file" ] && [ ! -L "$file" ]; then
        continue
    fi
    if [ ! -f "$file" ] || [ -L "$file" ] || [ "$(stat -c '%u:%g:%a' "$file")" != 568:568:664 ]; then
        echo "Unexpected file type, owner or mode for $file" >&2
        exit 1
    fi
    count=$((count + 1))
done
if [ "$count" != 4 ]; then
    echo "Expected four canary files, found $count" >&2
    exit 1
fi
sha256sum -c /checks/files.sha256
