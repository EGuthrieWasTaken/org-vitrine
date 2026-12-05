#!/usr/bin/env bash
# Heal the service's own clone when it has been stuck for a while (design.md decision 9).
#
# The backend has no tool that can reset or clean, by design, so a clone that is diverged from its
# remote, or that holds changes the service did not make, cannot be repaired through the tools. The
# clone is disposable: the service keeps every comment that is not yet confirmed in its own
# database and writes it again, and the comment id check prevents a duplicate. So after a
# configured delay this script resets the clone to the remote's tip, and does nothing else.
#
# It refuses to run unless CLONE_PATH is the root of a work tree whose origin and branch are the
# configured ones, so a wrong path in a cron line cannot reset someone's other repository.
#
# "Stuck" means: the clone's history is not an ancestor of the remote's tip (an unpushed or
# diverging commit), or its work tree has changes. The first time it sees that, it only records the
# time. It resets only when the same state has lasted HEAL_AFTER_SECONDS (default 3600). Any run
# that finds the clone healthy forgets the record.
#
# usage: heal-clone.sh [config-file]      (needs STATE_DIR in the configuration)
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=lib.sh
. "$here/lib.sh"

load_config "${1:-}"
[ -n "${STATE_DIR:-}" ] || die "STATE_DIR is not set in the configuration" 2
HEAL_AFTER_SECONDS="${HEAL_AFTER_SECONDS:-3600}"
case "$HEAL_AFTER_SECONDS" in
    '' | *[!0-9]*) die "HEAL_AFTER_SECONDS must be a whole number" 2 ;;
esac
check_clone
check_idle

mkdir -p "$STATE_DIR"
mark="$STATE_DIR/stuck-since"
git -C "$CLONE_PATH" fetch --quiet origin "$BRANCH"

stuck=0
git -C "$CLONE_PATH" merge-base --is-ancestor HEAD FETCH_HEAD || stuck=1
[ -z "$(git -C "$CLONE_PATH" status --porcelain)" ] || stuck=1

if [ "$stuck" = 0 ]; then
    rm -f "$mark"
    echo "org-vitrine host: the clone is healthy"
    exit 0
fi

now=$(date +%s)
if [ ! -s "$mark" ]; then
    echo "$now" >"$mark"
    if [ "$HEAL_AFTER_SECONDS" -ne 0 ]; then
        echo "org-vitrine host: the clone looks stuck; waiting ${HEAL_AFTER_SECONDS}s before resetting it"
        exit 0
    fi
fi
since=$(cat "$mark")
case "$since" in
    '' | *[!0-9]*) die "the state file is damaged; delete it" 2 ;;
esac
if [ $((now - since)) -lt "$HEAL_AFTER_SECONDS" ]; then
    echo "org-vitrine host: the clone is still stuck; $((HEAL_AFTER_SECONDS - (now - since)))s to go"
    exit 0
fi
git -C "$CLONE_PATH" reset --hard --quiet FETCH_HEAD
rm -f "$mark"
echo "org-vitrine host: the clone was reset to the remote"
