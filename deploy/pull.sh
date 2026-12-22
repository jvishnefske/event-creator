#!/bin/sh
# Gitless deploy for event-creator: fetch the signed deploy bundle and the
# signed image from GHCR, verify both signatures name the publish workflow on
# master, install the quadlet pinned to the verified image digest, and restart
# the service if anything changed. Hosts never clone git.
#
# Needs: cosign (v2+), oras (v1.2+), podman (4.4+ for quadlets), systemd.
# Runs as root from event-creator-pull.timer.
set -eu

CONF_DIR=${CONF_DIR:-/etc/makeict}
QUADLET_DIR=${QUADLET_DIR:-/etc/containers/systemd}
STATE_DIR=${STATE_DIR:-/var/lib/makeict-deploy/event-creator}
LIBEXEC_DIR=${LIBEXEC_DIR:-/usr/local/libexec/makeict}
UNIT_DIR=${UNIT_DIR:-/etc/systemd/system}
SERVICE=event-creator.service

# The only signer accepted for the image and the deploy bundle.
SIGNER_ISSUER=https://token.actions.githubusercontent.com
SIGNER_IDENTITY=https://github.com/jvishnefske/event-creator/.github/workflows/publish.yml@refs/heads/master
IMAGE_REPO=ghcr.io/jvishnefske/event-creator
DEPLOY_REPO=ghcr.io/jvishnefske/event-creator-deploy

log() { printf '%s\n' "event-creator-pull: $*" >&2; }

# Optional root-owned KEY=value overrides (e.g. for a fork); never executed.
read_overrides() {
    overrides_file=$1
    [ -r "$overrides_file" ] || return 0
    while IFS='=' read -r key value; do
        case "$key" in
            SIGNER_ISSUER) SIGNER_ISSUER=$value ;;
            SIGNER_IDENTITY) SIGNER_IDENTITY=$value ;;
            IMAGE_REPO) IMAGE_REPO=$value ;;
            DEPLOY_REPO) DEPLOY_REPO=$value ;;
            *) ;;
        esac
    done < "$overrides_file"
}
read_overrides "$CONF_DIR/event-creator-identity.env"

check_digest() {
    digest=$1
    case "$digest" in
        sha256:*) ;;
        *) log "unexpected digest: $digest"; exit 1 ;;
    esac
    hex=${digest#sha256:}
    if [ "${#hex}" -ne 64 ] || [ -n "$(printf '%s' "$hex" | tr -d '0-9a-f')" ]; then
        log "malformed digest: $digest"
        exit 1
    fi
}

verify() {
    reference=$1
    cosign verify \
        --certificate-oidc-issuer "$SIGNER_ISSUER" \
        --certificate-identity "$SIGNER_IDENTITY" \
        "$reference" > /dev/null
}

check_repo() {
    repository=$1
    if [ -n "$(printf '%s' "$repository" | tr -d 'a-z0-9./_-')" ]; then
        log "unexpected repository name: $repository"
        exit 1
    fi
}
check_repo "$IMAGE_REPO"
check_repo "$DEPLOY_REPO"

deploy_digest=$(oras resolve "$DEPLOY_REPO:main")
image_digest=$(oras resolve "$IMAGE_REPO:main")
check_digest "$deploy_digest"
check_digest "$image_digest"

verify "$DEPLOY_REPO@$deploy_digest"
verify "$IMAGE_REPO@$image_digest"

mkdir -p "$STATE_DIR"
wanted="$deploy_digest $image_digest"
current=$(cat "$STATE_DIR/deployed" 2>/dev/null || true)
if [ "$wanted" = "$current" ]; then
    exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT INT TERM
oras pull --output "$work" "$DEPLOY_REPO@$deploy_digest" > /dev/null
tar -xzf "$work/deploy.tar.gz" -C "$work" --no-same-owner --no-same-permissions
bundle="$work/deploy"

podman pull "$IMAGE_REPO@$image_digest" > /dev/null

install -d -m 0755 "$QUADLET_DIR" "$LIBEXEC_DIR" "$UNIT_DIR"
# Pin the verified digest in the unit itself (podman 4.x has no quadlet drop-ins).
sed "s|^Image=.*|Image=$IMAGE_REPO@$image_digest|" "$bundle/event-creator.container" \
    > "$work/event-creator.container"
install -m 0644 "$work/event-creator.container" "$QUADLET_DIR/event-creator.container"
install -m 0644 "$bundle/systemd/event-creator-pull.service" "$UNIT_DIR/event-creator-pull.service"
install -m 0644 "$bundle/systemd/event-creator-pull.timer" "$UNIT_DIR/event-creator-pull.timer"
# Takes effect on the next run.
install -m 0755 "$bundle/pull.sh" "$LIBEXEC_DIR/event-creator-pull.sh"

systemctl daemon-reload
systemctl restart "$SERVICE"
printf '%s\n' "$wanted" > "$STATE_DIR/deployed"
log "deployed image $image_digest with bundle $deploy_digest"
