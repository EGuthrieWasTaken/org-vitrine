#!/usr/bin/env bash
# The host-side pull for the strict layout (design.md decision 9, "Profile A host pull").
#
# The backend refuses a pull that would change files outside the org folder, so when the owner
# pushes anything else, the backend's own pushes start failing as non-fast-forward until someone
# pulls on the host. Run this on a timer (the unRAID User Scripts plugin works) as the user that
# owns the clone. It never deletes a lock and never discards anything: it only runs
# `git pull --rebase`, which replays an unpushed commit of the service on top of the new history.
#
# usage: pull-clone.sh [config-file]      (default: $ORG_VITRINE_HOST_CONF or /etc/org-vitrine/host.conf)
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=lib.sh
. "$here/lib.sh"

load_config "${1:-}"
check_clone
check_idle
if [ -n "$(git -C "$CLONE_PATH" status --porcelain)" ]; then
    echo "org-vitrine host: the clone has uncommitted changes (the backend may be mid-write); not pulling" >&2
    exit 75
fi
# A rebase writes commits, so it needs an identity; the service's own commits keep their author.
git -C "$CLONE_PATH" \
    -c "user.name=${COMMITTER_NAME:-org-vitrine host}" \
    -c "user.email=${COMMITTER_EMAIL:-vitrine-host@example.invalid}" \
    pull --rebase --quiet origin "$BRANCH"
echo "org-vitrine host: pulled"
