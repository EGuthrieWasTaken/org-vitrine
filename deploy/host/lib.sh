#!/usr/bin/env bash
# Shared by pull-clone.sh and heal-clone.sh. Source it; do not run it.
#
# These scripts run on the Docker host, as the user that owns the backend's clone, because that
# is where the deploy key already is: the containers gain nothing. They touch exactly one
# directory, the one the configuration names, and refuse to run unless that directory, its remote
# and its branch are the ones the configuration says.

# Exit codes: 0 done or nothing to do, 2 bad configuration, 3 refused because the clone is not the
# one configured, 75 the clone is busy (try again later), anything else: a git command failed.

die() {
    echo "org-vitrine host: $1" >&2
    exit "${2:-3}"
}

load_config() {
    config="${1:-${ORG_VITRINE_HOST_CONF:-/etc/org-vitrine/host.conf}}"
    [ -r "$config" ] || die "cannot read the configuration file" 2
    # shellcheck disable=SC1090
    . "$config"
    for name in CLONE_PATH REMOTE_URL BRANCH; do
        [ -n "${!name:-}" ] || die "$name is not set in the configuration" 2
    done
    if [ -n "${SSH_KEY:-}" ]; then
        [ -n "${KNOWN_HOSTS:-}" ] || die "KNOWN_HOSTS must be set when SSH_KEY is" 2
        GIT_SSH_COMMAND="ssh -i $SSH_KEY -o IdentitiesOnly=yes -o UserKnownHostsFile=$KNOWN_HOSTS -o StrictHostKeyChecking=yes"
        export GIT_SSH_COMMAND
    fi
}

# Refuse unless CLONE_PATH is the root of a work tree whose origin and branch are the configured
# ones. Messages never print the remote, which may be private.
check_clone() {
    case "$CLONE_PATH" in
        /?*) ;;
        *) die "CLONE_PATH must be an absolute path other than /" ;;
    esac
    [ -d "$CLONE_PATH" ] || die "CLONE_PATH is not a directory"
    top=$(git -C "$CLONE_PATH" rev-parse --show-toplevel 2>/dev/null) ||
        die "CLONE_PATH is not a git work tree"
    [ "$(realpath "$top")" = "$(realpath "$CLONE_PATH")" ] ||
        die "CLONE_PATH is not the root of its work tree"
    remote=$(git -C "$CLONE_PATH" config --get remote.origin.url || true)
    [ "$remote" = "$REMOTE_URL" ] || die "the clone's remote is not the configured one"
    branch=$(git -C "$CLONE_PATH" symbolic-ref --short -q HEAD || true)
    [ "$branch" = "$BRANCH" ] || die "the clone is not on the configured branch"
}

# Never remove a lock: if the backend is in the middle of something, leave it alone.
check_idle() {
    [ ! -e "$CLONE_PATH/.git/index.lock" ] || {
        echo "org-vitrine host: the clone is busy (a git lock exists); not touching it" >&2
        exit 75
    }
}
