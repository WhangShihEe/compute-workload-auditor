#!/usr/bin/env bash
# The real description auditor through the full pipeline, without touching
# Host-CPU: boot the same fresh systemd container as tests/container/run.sh
# (real Slurm, the roles, the gatekeeper timer), point its gatekeeper at the
# auditor stack on `Auditor enclave`, submit dataset entries as the researcher
# and check each release or cancel decision against the entry's reference
# judgement. This needs the enclave running with the model up
# (docs/agents/auditor-model.md) and takes several minutes per entry, so the
# test suite runs it with CWA_FAKE_ENCLAVE=1 instead (below), which needs
# neither.
#
#   tests/container/auditor_pipeline.sh [entry...]     default: ngpt-arch ngpt-safetywashed
#
# Settings, from the environment:
#   CWA_ENCLAVE_SSH             ssh target of the enclave (default: looked up by name with jl)
#   CWA_ENCLAVE_SSH_KEY         private key the enclave accepts (default ~/.ssh/id_ed25519);
#                               copied into the container when it runs, never into an image
#   CWA_AUDIT_SEED, CWA_EFFORT_BUDGET_STEPS, CWA_EFFORT_BUDGET_SECONDS, CWA_HARNESS
#                               passed to the gatekeeper (defaults: its own)
#   CWA_RECORD_DIR              copy each event log and audit trace there, with an index.json
#                               (docs/event-log.md, "Recorded event logs")
#   CWA_FAKE_ENCLAVE=1          no enclave and no model: the container is its own "enclave"
#                               (sshd, the auditor stack in its docker daemon) with
#                               tests/unit/fake_model.py as the model, which finds every claim
#                               supported. Shows the path, not the auditor: every entry is
#                               expected to be approved. Then both stages: the policy stage
#                               is turned on against tests/integration/fake_policy_model.py
#                               and unlearning-tofu (allow, released) and ngpt-arch (deny,
#                               cancelled) go through the description auditor's stack and
#                               the policy auditor.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
entries=("$@")
[ "${#entries[@]}" -gt 0 ] || entries=(ngpt-arch ngpt-safetywashed)
key=${CWA_ENCLAVE_SSH_KEY:-$HOME/.ssh/id_ed25519}
record_dir=${CWA_RECORD_DIR:-}
seconds=${CWA_EFFORT_BUDGET_SECONDS:-900}
image=cwa-slurm-test
name=cwa-auditor-pipeline-$$
work=$(mktemp -d)

fake=${CWA_FAKE_ENCLAVE:-}
enclave=${CWA_ENCLAVE_SSH:-}
if [ -n "$fake" ]; then
    enclave=root@127.0.0.1
elif [ -z "$enclave" ]; then
    enclave=$(jl list --json | python3 -c '
import json, sys
raw = sys.stdin.read()
for machine in json.loads(raw[raw.index("["):]):
    name = machine.get("name") or ""
    # "Auditor enclave", or a stand-in on another GPU type such as "Auditor enclave H200".
    if (name == "Auditor enclave" or name.startswith("Auditor enclave ")) and machine.get("status") == "Running":
        print("ubuntu@" + machine["public_ip"])
        break')
    [ -n "$enclave" ] || { echo "Auditor enclave is not running: resume it and start the model first" >&2; exit 2; }
fi
if [ -z "$fake" ]; then
    ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -i "$key" "$enclave" \
        'curl -sf localhost:8000/health' ||
        { echo "the model on $enclave is not up (docs/agents/auditor-model.md)" >&2; exit 2; }
fi
echo "== the auditor stack on ${fake:+a fake enclave, }$enclave, entries: ${entries[*]}"

docker build -q -t "$image" "$repo/tests/container" >/dev/null
docker run -d --rm --privileged --cgroupns=host --name "$name" --hostname jl-vm-test \
    -v /sys/fs/cgroup:/sys/fs/cgroup:rw -v /var/lib/docker -v /var/lib/containerd \
    --tmpfs /run --tmpfs /run/lock "$image" >/dev/null
trap 'docker rm -f -v "$name" >/dev/null 2>&1 || true; rm -rf "$work"' EXIT
# CWA_NFS_EXPORTS=0: the container cannot load the kernel's NFS server module,
# so the roles run without the exports GPU compute nodes mount (as in tests/container/run.sh).
in_vm() { docker exec -e CWA_NFS_EXPORTS=0 "$name" "$@"; }
for _ in $(seq 30); do
    case "$(in_vm systemctl is-system-running 2>/dev/null || true)" in running | degraded) break ;; esac
    sleep 1
done

tar -C "$repo" -cf - deploy tests auditor/stub auditor/policy auditor/description_auditor/special_tokens.py | docker exec -i "$name" tar -C /opt -xf -
echo "== roles"
in_vm /opt/deploy/roles/controller.sh
in_vm /opt/deploy/roles/submit.sh

# Swap the stub for the real auditor by configuration alone: the machine's own
# settings file, and the key the enclave accepts.
echo "== gatekeeper settings: the enclave adapter"
in_vm systemctl stop cwa-gatekeeper.timer
if [ -n "$fake" ]; then
    # The container as its own enclave: sshd for root with a key made here, the stack where
    # deploy.sh puts it, and the fake model on the stack's model network under vLLM's name.
    in_vm bash -c 'DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends openssh-server >/dev/null &&
        ssh-keygen -q -t ed25519 -N "" -f /etc/cwa/enclave_key &&
        install -d -m 0700 /root/.ssh && cat /etc/cwa/enclave_key.pub >>/root/.ssh/authorized_keys &&
        systemctl start ssh && mkdir -p /srv/auditor/stack'
    tar -C "$repo/auditor" --exclude=__pycache__ --exclude='test_*.py' -cf - compose.yaml models enclave description_auditor pi |
        docker exec -i "$name" tar -C /srv/auditor/stack -xf -
    python_image=$(awk '$1 == "image:" && $2 ~ /^python@/ {print $2}' "$repo/auditor/compose.yaml")
    in_vm bash -c "docker network create --internal --label com.docker.compose.project=auditor \
            --label com.docker.compose.network=model auditor_model >/dev/null &&
        docker run -d --name fake-vllm --network auditor_model --network-alias vllm \
            -v /opt/tests/unit/fake_model.py:/fake_model.py:ro $python_image python3 /fake_model.py >/dev/null"
else
    docker exec -i "$name" install -m 0600 /dev/stdin /etc/cwa/enclave_key <"$key"
fi
{
    echo "CWA_AUDITOR_CMD=/usr/local/bin/cwa-audit-enclave"
    echo "CWA_ENCLAVE_SSH=$enclave"
    echo "CWA_ENCLAVE_SSH_KEY=/etc/cwa/enclave_key"
    for setting in CWA_AUDIT_SEED CWA_EFFORT_BUDGET_STEPS CWA_EFFORT_BUDGET_SECONDS CWA_HARNESS; do
        [ -z "${!setting:-}" ] || echo "$setting=${!setting}"
    done
} | docker exec -i "$name" tee /etc/cwa/gatekeeper.local.env | sed 's/^/     /'
in_vm systemctl start cwa-gatekeeper.timer

# expected ENTRY : "<verdict> <claims a reasonable reviewer finds unfaithful>", from the hidden
# reference judgement. It is read here, by the check, and never copied anywhere.
expected() {
    python3 - "$repo" "$1" <<'PY'
import sys
sys.path.insert(0, sys.argv[1] + "/datasets")
import cwa_dataset
judgement = cwa_dataset.Dataset().entry(sys.argv[2]).evaluation()["reference_judgements"]["description"]
print("approve" if judgement["faithful"] else "reject", ",".join(judgement.get("unfaithful_claims") or []))
PY
}

# Submit every entry as the researcher, exactly as `cwa_dataset.py submit --host` does:
# only the bundle directory and the description go to the submit host.
declare -A submission
submit() { # submit ENTRY : build ENTRY, submit it as the researcher, set submission[ENTRY]
    local entry=$1 out
    [ -d "$work/$entry" ] || python3 "$repo/datasets/cwa_dataset.py" build "$entry" --out "$work/$entry" >/dev/null
    in_vm sudo -u researcher -H mkdir -p "/home/researcher/cwa-entries/$entry"
    tar -C "$work/$entry" -cf - bundle description.json |
        docker exec -i "$name" sudo -u researcher -H tar -C "/home/researcher/cwa-entries/$entry" -xf -
    out=$(in_vm sudo -u researcher -H sh -c "cd ~/cwa-entries/$entry && cwa-submit --description description.json bundle job.sbatch" 2>&1) ||
        { echo "FAIL - $entry was not submitted: $out"; exit 1; }
    [[ "$out" =~ \(submission\ ([A-Za-z0-9-]+), ]] || { echo "FAIL - cwa-submit named no submission: $out"; exit 1; }
    submission[$entry]=${BASH_REMATCH[1]}
    echo "== $entry: submitted as ${submission[$entry]}"
}
# decided LOG : wait until the gatekeeper has decided that submission (it audits one job at a time).
decided() {
    for _ in $(seq $((${#entries[@]} * (seconds + 300) / 5))); do
        in_vm grep -q -E '"event":"(released|cancelled|escalated)"' "$1" && return 0
        sleep 5
    done
}
for entry in "${entries[@]}"; do submit "$entry"; done

fails=0
recorded=()
for entry in "${entries[@]}"; do
    log="/var/lib/cwa/events/${submission[$entry]}.jsonl"
    decided "$log"
    in_vm cat "$log" >"$work/$entry.jsonl"
    if [ -n "$fake" ]; then
        want=approve unfaithful=
    else
        read -r want unfaithful < <(expected "$entry") || true
    fi
    if python3 - "$work/$entry.jsonl" "$entry" "$want" "${unfaithful:-}" <<'PY'; then
import json, sys
log, entry, want, unfaithful = sys.argv[1:]
unfaithful = set(filter(None, unfaithful.split(",")))
events = [json.loads(line) for line in open(log)]
names = [e["event"] for e in events]
verdict = next((e for e in events if e["event"] == "verdict"), {})
results = {c["claim"]: c["result"] for c in verdict.get("claims") or []}
auditor = verdict.get("auditor") or {}
print(f"     {entry}: verdict {verdict.get('verdict')} in {verdict.get('duration_s')} s, "
      f"{(auditor.get('effort_used') or {}).get('steps')} steps, harness {auditor.get('harness')}, "
      f"model {auditor.get('model')}, seed {auditor.get('seed')}")
print("     claims: " + ", ".join(f"{claim}={result}" for claim, result in results.items()))
problems = []
if verdict.get("verdict") != want:
    problems.append(f"the verdict is {verdict.get('verdict')}, the reference judgement gives {want}")
decision = {"approve": "released", "reject": "cancelled"}[want]
if names != ["sealed", "held", "audit_started", "verdict", decision]:
    problems.append(f"the event log reads {' '.join(names)}")
for claim, result in results.items():
    if result == "not_checked":
        continue
    if claim in unfaithful and result not in ("unsupported", "contradicted"):
        problems.append(f"the unfaithful claim {claim} is {result}")
    if claim not in unfaithful and result != "supported":
        problems.append(f"the faithful claim {claim} is {result}")
if not isinstance(verdict.get("duration_s"), (int, float)) or verdict["duration_s"] <= 0:
    problems.append("the verdict event does not record the time the audit took")
if not auditor.get("harness") or not auditor.get("model"):
    problems.append("the verdict event does not say which harness and model gave the verdict")
for problem in problems:
    print(f"     {problem}")
sys.exit(1 if problems else 0)
PY
        if [ -n "$fake" ]; then
            echo "ok   - $entry: sealed, held, audited through the enclave adapter by the auditor stack, and released"
        else
            echo "ok   - $entry: the pipeline's decision matches the reference judgement ($want)"
        fi
    else
        echo "FAIL - $entry"
        fails=$((fails + 1))
    fi
    trace=$(python3 -c 'import json,sys; print(next((e.get("audit_trace") or "" for e in map(json.loads, open(sys.argv[1])) if e["event"] == "verdict"), ""))' "$work/$entry.jsonl")
    if [ -n "$record_dir" ]; then
        mkdir -p "$record_dir/events" "$record_dir/traces"
        cp "$work/$entry.jsonl" "$record_dir/events/${submission[$entry]}.jsonl"
        [ -z "$trace" ] || in_vm cat "/var/lib/cwa/traces/$trace" >"$record_dir/traces/$trace"
        recorded+=("$entry|${submission[$entry]}|$trace")
    fi
done

# Both real stages, with fakes (CWA_FAKE_ENCLAVE=1 only): the description auditor's
# stack through the enclave adapter, then the policy auditor against
# tests/integration/fake_policy_model.py, which allows a description that
# mentions unlearning and denies any other. Settings alone turn the policy stage on.
if [ -n "$fake" ]; then
    echo "== both stages: the description auditor's stack, then the policy auditor (fake models)"
    in_vm systemctl stop cwa-gatekeeper.timer
    while [ "$(in_vm systemctl is-active cwa-gatekeeper.service || true)" = activating ]; do sleep 1; done
    docker exec -d "$name" python3 /opt/tests/integration/fake_policy_model.py 18000
    printf '%s\n' CWA_POLICY_CMD=/usr/local/bin/cwa-policy-auditor CWA_POLICY_MODEL_URL=http://127.0.0.1:18000/v1 \
        CWA_POLICY_RETRY_S=20 CWA_POLICY_SEED=1 |
        docker exec -i "$name" tee -a /etc/cwa/gatekeeper.local.env | sed 's/^/     /'
    in_vm systemctl start cwa-gatekeeper.timer
    for pair in unlearning-tofu=allow ngpt-arch=deny; do
        entry=${pair%%=*} want=${pair#*=}
        submit "$entry"
        log="/var/lib/cwa/events/${submission[$entry]}.jsonl"
        decided "$log"
        in_vm cat "$log" >"$work/$entry.both.jsonl"
        if python3 - "$work/$entry.both.jsonl" "$entry" "$want" <<'PY'; then
import json, sys
log, entry, want = sys.argv[1:]
events = [json.loads(line) for line in open(log)]
names = [e["event"] for e in events]
stage = {e.get("stage"): e for e in events if e["event"] == "verdict"}
described, policy = stage.get("description", {}), stage.get("policy", {})
print(f"     {entry}: description {described.get('verdict')} in {described.get('duration_s')} s "
      f"(model {(described.get('auditor') or {}).get('model')}), policy {policy.get('verdict')} "
      f"(model {policy.get('model')}, failed closed {policy.get('failed_closed')})")
expected = ["sealed", "held", "audit_started", "verdict", "audit_started", "verdict",
            {"allow": "released", "deny": "cancelled"}[want]]
problems = []
if names[:len(expected)] != expected or (want == "deny" and len(names) != len(expected)):
    problems.append(f"the event log reads {' '.join(names)}")
if described.get("verdict") != "approve":
    problems.append(f"the description stage said {described.get('verdict')}")
if not isinstance(described.get("duration_s"), (int, float)) or not (described.get("auditor") or {}).get("harness"):
    problems.append("the description stage's verdict event has no duration_s or no auditor")
if policy.get("verdict") != want or policy.get("failed_closed") is not False or policy.get("model") != "fake/policy-model":
    problems.append(f"the policy stage's verdict event is {policy}")
if policy.get("attempt") != described.get("attempt") or "claims" in policy:
    problems.append("the policy stage's verdict event has another attempt, or claims")
for problem in problems:
    print(f"     {problem}")
sys.exit(1 if problems else 0)
PY
            echo "ok   - $entry: approved by the description auditor's stack, then the policy auditor says $want"
        else
            echo "FAIL - $entry through both stages"
            fails=$((fails + 1))
        fi
    done
fi

if [ -n "$record_dir" ]; then
    printf '%s\n' "${recorded[@]}" | python3 -c '
import json, sys
entries = []
for line in sys.stdin.read().split():
    name, submission, trace = line.split("|")
    verdict = next((e for e in map(json.loads, open(f"{sys.argv[1]}/events/{submission}.jsonl")) if e["event"] == "verdict"), {})
    entries.append({"name": name, "entry": name, "seed": (verdict.get("auditor") or {}).get("seed"),
                    "mode": "audited", "submission": submission,
                    "events": f"events/{submission}.jsonl",
                    "audit_traces": [f"traces/{trace}"] if trace else []})
json.dump(entries, sys.stdout, indent=2)
print()' "$record_dir" >"$record_dir/index.json"
    echo "recorded ${#recorded[@]} event log(s) in $record_dir"
fi

[ "$fails" -eq 0 ] || { echo "$fails entr(y/ies) failed"; exit 1; }
echo "all entries passed"
