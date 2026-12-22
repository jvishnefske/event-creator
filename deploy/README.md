# Gitless deployment

Hosts never `git clone` this repository and never build anything. CI publishes two
artifacts to GHCR from `master`, each signed by digest with cosign keyless signing
(GitHub OIDC → Fulcio certificate → Rekor):

| artifact | contents |
| --- | --- |
| `ghcr.io/jvishnefske/event-creator:main` (+ `sha-<short>`) | the app image (`Dockerfile`, uid 10001) |
| `ghcr.io/jvishnefske/event-creator-deploy:main` (+ `sha-<short>`) | this `deploy/` directory as an OCI artifact (`deploy.tar.gz`) |

On the host, `event-creator-pull.timer` runs `pull.sh` every 15 minutes:

1. `oras resolve` both `:main` tags to digests;
2. `cosign verify` each digest, accepting only certificates issued by
   `https://token.actions.githubusercontent.com` to
   `https://github.com/jvishnefske/event-creator/.github/workflows/publish.yml@refs/heads/master`;
3. if either digest changed: `oras pull` the bundle by digest, `podman pull` the image by
   digest, install `event-creator.container` into `/etc/containers/systemd/` with `Image=`
   rewritten to the verified digest, install the timer units and the new `pull.sh`,
   `systemctl daemon-reload`, restart `event-creator.service`.

Anything unsigned, signed by another workflow, branch or fork, or tampered with fails step 2
and nothing changes on the host.

### Why not `AutoUpdate=registry` / a `policy.json` signature rule

`podman auto-update` pulls a new `:main` and restarts with only the checks in
`/etc/containers/policy.json`. containers/image can match Fulcio certificates only by
`subjectEmail` (see `containers-policy.json(5)`), while GitHub Actions certificates carry the
workflow as a URI SAN, so a policy cannot express "signed by this workflow on master". Using
auto-update would therefore run images without the identity check. The quadlet sets
`Pull=never` and `pull.sh` does the verification instead; leave `podman-auto-update.timer`
disabled for this unit. If podman-native enforcement is wanted later, switch publishing to a
cosign key pair (public key in `policy.json` `sigstoreSigned.keyPath`) and then
`AutoUpdate=registry` becomes safe.

## One-time host setup

Requires podman ≥ 4.4 (quadlets), cosign ≥ 2, oras ≥ 1.2, systemd.

```sh
install -d -m 0755 /etc/makeict/event-creator /usr/local/libexec/makeict
install -m 0644 settings.ini /etc/makeict/event-creator/settings.ini   # from ../settings.example.ini, no secrets
install -m 0600 event-creator.env /etc/makeict/event-creator.env        # from event-creator.env.example
# bootstrap pull.sh once (later runs update it from the verified bundle):
oras pull --output /tmp/ec ghcr.io/jvishnefske/event-creator-deploy:main
tar -xzf /tmp/ec/deploy.tar.gz -C /tmp/ec   # inspect before trusting the first copy
install -m 0755 /tmp/ec/deploy/pull.sh /usr/local/libexec/makeict/event-creator-pull.sh
/usr/local/libexec/makeict/event-creator-pull.sh        # verifies, installs, starts
systemctl enable --now event-creator-pull.timer
```

The container listens on `127.0.0.1:8000`; put the host's TLS reverse proxy (nginx, Caddy) in
front of it. State (SQLite database if used, uploads, OAuth tokens) lives in the
`event-creator-data` volume; the root filesystem is read-only, the process runs as uid 10001 in
an automatic user namespace with no capabilities.

Rollback: retag a previous `sha-<short>` image and bundle as `main` is not possible without the
signing workflow, so roll back by reverting on `master`; the timer deploys the re-signed result.
