-- Slurm job_submit plugin (ADR-0004, ADR-0007). Installed by
-- deploy/roles/controller.sh as /etc/slurm/job_submit.lua and run by slurmctld
-- on every submission. It must return quickly: slurmctld is blocked while it
-- runs, so it never reads or hashes code and never runs an audit.
--
-- A job must carry a bundle digest in its comment, "bundle=sha256:<64 hex>",
-- and that bundle must be in the bundle store. It must also name its
-- submission, "submission=<id>", because that is how the gatekeeper finds its
-- description and event log. cwa-submit puts both there.
-- Anything else is rejected here, at submission. A valid job is accepted in
-- the held state (priority 0, which only an administrator can lift); the
-- gatekeeper releases or cancels it later.

local BUNDLE_STORE = "/var/lib/cwa/bundles"

local function reject(message)
    slurm.log_user("job rejected: %s. Seal and submit with: cwa-submit --description <file> <dir>", message)
    return slurm.ERROR
end

function slurm_job_submit(job_desc, part_list, submit_uid)
    local hex = string.match(job_desc.comment or "", "bundle=sha256:([0-9a-f]+)")
    if hex == nil then
        return reject("it carries no bundle digest")
    end
    if #hex ~= 64 then
        return reject("its bundle digest is not a SHA-256")
    end
    local bundle = io.open(BUNDLE_STORE .. "/" .. hex .. ".tar", "r")
    if bundle == nil then
        return reject("bundle sha256:" .. hex .. " is not in the bundle store")
    end
    bundle:close()
    if string.match(job_desc.comment, "submission=[%w-]+") == nil then
        return reject("it names no submission")
    end
    -- The gatekeeper audits and releases one job per submission.
    if job_desc.array_inx ~= nil then
        return reject("job arrays are not supported")
    end
    job_desc.priority = 0
    return slurm.SUCCESS
end

function slurm_job_modify(job_desc, job_rec, part_list, modify_uid)
    return slurm.SUCCESS
end

return slurm.SUCCESS
