#!/bin/sh
# E (QA): core.hooksPath set to the empty string: does git run .git/hooks/pre-push? Usage: sh emptypath.sh <scratch dir>
set -e; export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null; rm -rf "$1"; mkdir -p "$1"; cd "$1"
git init -q --bare r.git; git clone -q r.git w 2>/dev/null; cd w
printf '#!/bin/sh\necho HOOK-RAN >&2; exit 1\n' > .git/hooks/pre-push; chmod +x .git/hooks/pre-push
git -c user.name=t -c user.email=1+t@users.noreply.github.com commit -q --allow-empty -m m
git config core.hooksPath ""
if git push -q origin HEAD:refs/heads/x; then echo "core.hooksPath='': push accepted, the hook did not run"; else echo "the hook ran"; fi
