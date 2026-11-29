#!/usr/bin/env bash
# Rebuild-from-scratch check without a cloud VM: boot a fresh Ubuntu 24.04
# systemd container, apply the controller and submit roles twice (the second
# run must change nothing and restart nothing), then run the hello-world
# integration check. Needs docker; the container is removed afterwards.
#
#   tests/container/run.sh
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
image=cwa-slurm-test
name=cwa-slurm-test-$$

docker build -q -t "$image" "$repo/tests/container" >/dev/null
docker run -d --rm --privileged --cgroupns=host --name "$name" --hostname jl-vm-test \
    -v /sys/fs/cgroup:/sys/fs/cgroup:rw --tmpfs /run --tmpfs /run/lock "$image" >/dev/null
trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT

in_vm() { docker exec "$name" "$@"; }

for _ in $(seq 30); do
    case "$(in_vm systemctl is-system-running 2>/dev/null || true)" in running | degraded) break ;; esac
    sleep 1
done

tar -C "$repo" -cf - deploy tests | docker exec -i "$name" tar -C /opt -xf -

echo "== first run"
in_vm /opt/deploy/roles/controller.sh
in_vm /opt/deploy/roles/submit.sh

started() { in_vm systemctl show -p ActiveEnterTimestampMonotonic --value slurmctld slurmd; }
before=$(started)

echo "== second run (must be a no-op)"
second=$(in_vm bash -c '/opt/deploy/roles/controller.sh 2>&1 && /opt/deploy/roles/submit.sh 2>&1')
echo "$second"
[ "$(echo "$second" | grep -c 'unchanged: already configured')" -eq 2 ] || { echo "FAIL - second run changed something"; exit 1; }
[ "$before" = "$(started)" ] || { echo "FAIL - second run restarted a Slurm daemon"; exit 1; }
echo "ok   - roles are idempotent"

echo "== integration check"
in_vm /opt/tests/integration/hello_world.sh
