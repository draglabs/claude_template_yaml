#!/bin/sh
# Starts the QA service. Run as root (or a user who may run docker) after the host directories exist,
# as the README's Install section says. Set FRONT_DOOR_NETWORK to the Docker network the front door is on.
set -eu

: "${FRONT_DOOR_NETWORK:?set FRONT_DOOR_NETWORK to the Docker network of the front door}"
IMAGE="${IMAGE:-qa-service:latest}"

# --network: no -p. The front door reaches the container by name on this network; nothing is published.
# --memory: a sign-in holds about 128 MiB for the password hash and the server hashes at most two at once (eight threads, qa/signin.py HASH_AT_ONCE).
# --init: a small init as PID 1 passes SIGTERM on. The service sets no signal handler; without --init
#   `docker stop` took about 3 seconds here, with it 0.1 second.
# --read-only, --tmpfs /tmp: the service writes only to its three directories (and /tmp, which SQLite may use).
# --cap-drop, --security-opt: nothing the service does needs a capability or a new privilege.
# The three -v mounts are all of the host the container sees.
exec docker run --detach \
  --name qa-service \
  --restart unless-stopped \
  --network "$FRONT_DOOR_NETWORK" \
  --memory 1g \
  --init \
  --user 10001:10001 \
  --read-only --tmpfs /tmp \
  --cap-drop ALL \
  --security-opt no-new-privileges \
  -v /etc/qa-service/projects:/etc/qa-service/projects \
  -v /etc/qa-service/secrets:/etc/qa-service/secrets \
  -v /var/lib/qa-service:/var/lib/qa-service \
  "$IMAGE"
