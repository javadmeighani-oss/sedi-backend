# Engineering agent governance reference

This public reference describes the compatibility process for the Founder Decision dated 2026-12-01. The approved project policy and decision records govern assignments. Obtain the current approved revision through the authorized project channel.

## Eligibility and onboarding

Any provider, model version, or hosting arrangement, including eligible local deployments, can qualify through the same capability checks. A provider name grants no privileges.

1. Supply the capability record below for the specific agent, model version, execution environment, and work package.
2. Start read-only. Verify the approved policy revision from the authorized source and demonstrate the required access, Git inspection, checkpointing, and evidence reporting without mutating project state.
3. The Founder confirms the package, accountable agent, permitted actions, and isolated worktree or repository. A different model version, permission set, environment, or instruction loader requires re-verification of the affected capabilities. Onboarding requires no change to the architecture, repositories, or authoritative policy.
4. Adapters only tell an agent how to locate, load, and verify that same policy. If automatic loading is unavailable or incomplete, explicitly verify the authorized revision before acting.

## Agent Capability Contract

Record the following in the approved internal records for each assignment.

- **Identity and runtime:** agent, provider or local distribution, model and version, execution environment, and accountable operator or session.
- **Access:** effective read and write scopes, repository and network access, execution and workflow permissions, and where project data may be processed. Separate demonstrated capabilities from permissions granted for the assignment.
- **Instructions:** policy source and revision, loading mechanism, proof that required instructions are available, and any tool limitations or conflicting instructions.
- **Ownership:** approved package, exact repository and worktree, branch and base commit, write owner, and handoff status.
- **Checkpoints and evidence:** authorized recording destination, ability to report Git and CI evidence, and any evidence the agent cannot verify.
- **Approvals:** permitted operations, operations requiring separate Founder approval, and references to approvals already granted.
- **Model capability:** the agent states what its model and environment can verify (reasoning depth on the task, tool use, test and Git execution). Capability, not a provider-specific model tier, decides whether a package is suitable; the Founder confirms suitability for each package.

Treat every unknown or unsupported capability as unavailable. If it is required for the proposed operation, stop that operation. Continue a narrower read-only inspection only when its prerequisites are verified. Resolve conflicting instructions or unclear authority with the Founder.

## Checkpoints and handoff

At each meaningful milestone and before handoff, record the package and owner, repository and exact worktree, branch, full HEAD, staged and unstaged changes, untracked work, last verified step, relevant test or CI evidence, unresolved discrepancies, and the next pending action. Keep commit and CI evidence in Git and its associated review records. Use the existing authorized decision and checkpoint records for ownership and continuity. Before assignment, check those records and active branches and pull requests for overlapping work.

The receiving agent first audits that information read-only against the actual worktree and existing evidence. Report conflicts before proceeding. Preserve unfinished work in place. Reset, clean, destructive overwrite, branch switch, and deletion require explicit Founder approval. Transfer write ownership only after the previous writer stops and the Founder confirms the successor. Parallel assignments require approved isolation and a single writer per worktree.

Keep one visible write-owner line in the current checkpoint: agent, package, worktree, branch, full HEAD, and time of the last update. The checkpoint is updated at the start of write ownership and at handoff. The decision entry of a package is appended only by the agent that owns that package, so two agents never edit the same entry; an agent that needs a correction to another owner's entry reports it instead.

Report `CODE_WRITTEN`, `LOCAL_TEST_PASS`, `CI_PASS`, `RUNTIME_PROVEN`, `PRODUCTION_ACTIVE`, and `USER_ACCEPTED` independently. Missing evidence leaves the corresponding state unverified.

## Approval boundaries

The Founder retains final authority over scope, architecture, assignment, and sensitive operations. Existing Git, testing, security, and release gates apply to every agent. A merge or deployment approval covers only the named package, pull request, and agent; a successor agent or a different package needs a new explicit approval. Assignment grants no authority to alter architecture, change production, migrate data, or modify secrets or environment settings. Keep credentials, private paths, personal data, and internal evidence out of public artifacts.
