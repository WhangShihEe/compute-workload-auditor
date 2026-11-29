#!/usr/bin/env bash
# Rebuild-from-scratch check without a cloud VM: boot a fresh Ubuntu 24.04
# systemd container, apply the controller and submit roles twice (the second
# run must change nothing and restart nothing), run the integration check
# (the dummy job end to end, audited by the stub auditor stack, which runs in
# a docker daemon of the container's own), and show that slurmctld calls the
# job_submit plugin. Needs docker; the container is removed afterwards.
#
#   tests/container/run.sh
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
image=cwa-slurm-test
name=cwa-slurm-test-$$

docker build -q -t "$image" "$repo/tests/container" >/dev/null
# The two anonymous volumes give the container's own docker daemon a
# filesystem it can stack image layers on; -v on rm removes them again.
docker run -d --rm --privileged --cgroupns=host --name "$name" --hostname jl-vm-test \
    -v /sys/fs/cgroup:/sys/fs/cgroup:rw -v /var/lib/docker -v /var/lib/containerd \
    --tmpfs /run --tmpfs /run/lock "$image" >/dev/null
trap 'docker rm -f -v "$name" >/dev/null 2>&1 || true' EXIT

# CWA_NFS_EXPORTS=0: the container cannot load the kernel's NFS server module,
# so the roles run without the exports GPU compute nodes mount.
in_vm() { docker exec -e CWA_NFS_EXPORTS=0 "$name" "$@"; }

for _ in $(seq 30); do
    case "$(in_vm systemctl is-system-running 2>/dev/null || true)" in running | degraded) break ;; esac
    sleep 1
done

tar -C "$repo" -cf - deploy tests auditor/stub | docker exec -i "$name" tar -C /opt -xf -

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

# Show that the controller role is what installs the plugin: swap in one that
# refuses everything without a word, then let the role put the repo's version
# back and see its own rejection message again.
echo "== job_submit hook"
submit() { in_vm sudo -u researcher -H sbatch --chdir=/home/researcher --wrap true >/dev/null 2>&1; }
docker exec -i "$name" tee /opt/deploy/slurm/job_submit.lua >/dev/null <<'LUA'
function slurm_job_submit(job_desc, part_list, submit_uid)
    return slurm.ERROR
end
function slurm_job_modify(job_desc, job_rec, part_list, modify_uid)
    return slurm.SUCCESS
end
return slurm.SUCCESS
LUA
in_vm /opt/deploy/roles/controller.sh
if submit; then echo "FAIL - a refusing job_submit plugin did not stop sbatch"; exit 1; fi
echo "ok   - slurmctld runs the installed job_submit plugin on submission"
docker exec -i "$name" tee /opt/deploy/slurm/job_submit.lua >/dev/null <"$repo/deploy/slurm/job_submit.lua"
in_vm /opt/deploy/roles/controller.sh
# The repo's plugin explains its refusal; the stand-in above says nothing.
refusal=$(in_vm sudo -u researcher -H sbatch --chdir=/home/researcher --wrap true 2>&1 || true)
grep -q "carries no bundle digest" <<<"$refusal" ||
    { echo "FAIL - the repo's job_submit plugin was not restored: $refusal"; exit 1; }
echo "ok   - rerunning the controller role installs a changed plugin"
