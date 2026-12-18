#!/usr/bin/env bash
# Copy deploy/, tests/, the stub auditor stack (auditor/stub) and the policy
# auditor (auditor/policy, with the special-token module it uses) to a machine
# over SSH and run role scripts there.
#
#   deploy/apply.sh ubuntu@10.0.0.3 controller submit
#
# Runs from any machine whose SSH key the target accepts (dev-machine reaches
# Host-CPU on its private IP). Roles run in the order given, as root.
set -euo pipefail

[ "$#" -ge 2 ] || { echo "usage: $0 <ssh-target> <role>..." >&2; exit 2; }
target=$1
shift

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
remote_dir=compute-workload-auditor-deploy

for role in "$@"; do
    [ -x "$repo/deploy/roles/$role.sh" ] || { echo "no such role: $role" >&2; exit 2; }
done

# remote_dir and role are fixed local values, meant to expand on this side.
# shellcheck disable=SC2029
{
    tar -C "$repo" -czf - deploy tests auditor/stub auditor/policy auditor/description_auditor/special_tokens.py |
        ssh "$target" "rm -rf $remote_dir && mkdir -p $remote_dir && tar -C $remote_dir -xzf -"

    for role in "$@"; do
        ssh "$target" "sudo $remote_dir/deploy/roles/$role.sh"
    done
}
