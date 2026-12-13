# Project registry implementation evidence

This is historical integration evidence from before the human approval feature. Its approval-issuer deferrals are superseded by [current human approval validation](human-approval-validation.md); original test results and scope are preserved.

Work is on `feature/007-project-registry`, based on clean `037b60a`. The original `feature/007-multi-project-platform` branch was left unchanged. `archive/red6-verified` preserves RED-6 at `e24e63d`; the original RED-5 connector has no source changes. The operator authorized committing this implementation and onboarding evidence on 2026-12-04. No push, production deployment, database credential rotation or changes to unrelated repositories occurred. The separately authorized local Windmill bootstrap-password replacement is recorded below.

## Changes

- Added `app/projects.py`, `project_api.py`, `project_schema.py`, `linear.py` and `integration_http.py`: trusted immutable PostgreSQL registry, separate authenticated registry writer, project-scoped Bearer authorization, identity-only provider lookup and bounded transport.
- Extended `app/migrate.py`, `workflow_store.py` and `main.py`: additive schema, registry-backed routes, principal-scoped reads, bounded/redacted requests and reuse of existing persistent graph. Generic workflow storage no longer imports pilot business constants.
- Kept `app/intake.py` as the explicit legacy pilot adapter, passing the original plan into workflow storage so prior pilot event digests/checkpoints remain compatible.
- Added `windmill/issue_dispatch.py`: manually invoked reusable connector with a fixed private URL and project-scoped Windmill secret reference. The existing pilot script remains unchanged.
- Updated Compose and `.env.example` for optional private project credentials and restricted writer credentials. The simulation overlay explicitly excludes the operator's `.env.projects` file. The harness generates only synthetic registry credentials for its isolated test stack.
- Added `tests/test_projects.py` and `test_projects_integration.py`; retained existing regressions. Updated architecture, security, persistence, deployment, README, quickstart and pilot documentation. New generic setup and security references are `docs/projects/generic-onboarding.md` and `docs/platform/project-registry.md`.

## Actual validation

Full `scripts/verify_red6.py` acceptance passed: **192 pytest tests passed, none skipped**, in 8.08 seconds for the test phase. Real PostgreSQL/LangGraph tests configure two independent synthetic projects through the administrator-authenticated API using the restricted writer login. Both dispatch, pause, retry with the same IDs and retrieve their own saved state. Foreign project tokens/configurations/runs/issues/repositories are denied. Future approval reads are scoped; foreign principal/operation bindings and self-approvals violate schema constraints. Runtime cannot update registry or issue scoped approvals. HTTP privilege overrides are rejected.

Generic Linear verification tests mock only provider transport and check every workspace/team/issue/project binding. The generic connector test verifies its secret namespace, fixed private URL and secret-free result. These are not proof of live Linear credentials, human identity validation or adversarial SQL/worker isolation.

The original RED-5 worker dispatch, private HTTP, PostgreSQL pause, duplicate job and exact checkpoint/state equality across container recreation also passed. Its Linear responses were explicitly simulated. Result: run `fd641400-e3c9-4c7a-802c-0eb2a294dbac`, thread `52bb4587-8083-42d5-8307-97fc2050c451`, isolated project `red6-verify-7088d8d5b2`. Test containers/networks were removed; volumes and private synthetic env file were retained.

As in the earlier merge verification, Docker's automatic subnet pool is exhausted. The harness ran through a temporary wrapper adding `/tmp/compose-red6-merge-networks.yaml`, an IPAM-only overlay assigning six previously selected `/28` test subnets under `10.253.240.0/24`. Repository network isolation/port settings were retained. The running user pilot was not recreated or migrated.

Python compilation, `git diff --check` and local documentation link checks passed. At this implementation-verification stage, new features were not yet enabled in the operator's live-development stack.

## Subsequent authorized local onboarding

On 2026-12-02, the operator selected the existing Redeeming Light pilot and explicitly authorized local onboarding secret generation. Distinct registry-administrator, registry-writer and project-service secrets were stored in ignored private files. Existing database passwords and pilot credentials were preserved; the same project's existing read-only Linear key was reused. The additive migration completed against retained volumes and the normal local stack started healthy.

The new internal registry project `redeeming-light-generic` preserves the original v1 project/event identity. Registration through the authenticated v2 API returned `registered`. Live read-only Linear verification, v2 dispatch, authenticated state retrieval and replay succeeded. PostgreSQL/API/intake restart preserved fingerprints of every run, intake event and checkpoint table; a subsequent live dispatch returned the original generic run/thread IDs. See the [project operator record](../projects/redeeming-light/generic-onboarding.md) for identifiers and remaining Windmill configuration. No workflow resumed, and execution/write flags remained false.

The legacy pilot preflight passed. A fresh Docker unit/regression run, with no network or real credentials, reported **156 passed, 36 skipped in 2.58 seconds**. Integration opt-ins were intentionally disabled for that run; the separate 192-test Docker acceptance above remains the complete synthetic integration evidence. Host execution was unavailable because no local virtualenv or host pytest installation exists. At this stage, generic Windmill worker execution remained unverified. This is local development evidence, not production deployment or readiness.

## Live Windmill verification on 2026-12-04

The operator authorized automatic local token creation and explicitly approved replacing Windmill's default bootstrap password. Normal login, authenticated password replacement, successful new login and rejected old login were verified. The new password is retained only in private ignored `.env`; database passwords and pilot service credentials were preserved. No authentication was bypassed and no credential row was edited directly.

Created the separate `redeeming-light-generic` Windmill workspace, restricted its membership/folder to the trusted operator, saved only its project-service token as a secret and imported the unchanged reviewed generic connector. The script's dependency lock completed. Two manual real worker jobs succeeded against live read-only Linear and private generic intake, returning the existing run/thread IDs, `awaiting_human_review` and false execution/write flags. All trigger counts were zero and the platform run/event/checkpoint fingerprints remained unchanged. Exact job IDs and hashes appear in the [project operator record](../projects/redeeming-light/generic-onboarding.md).

The one-hour workspace-bound onboarding token was rejected by the original pilot workspace. After verification, it and the task login sessions were revoked; rejection was checked. Its `.env` entry and private session file were removed. No application source changed during this operational step. No commit, push, automatic trigger, workflow resume, Codex execution, repository write or production deployment occurred.

## Limits and next operator actions

Ownership is administrator-attested service configuration, not a human identity provider. Registry entries and issue mappings are immutable; broader membership, update/revocation APIs and automated rotation remain unimplemented. Database/host administrators and platform SQL clients remain trusted; application token checks are not SQL RLS or a hardened worker sandbox. Future approval schema is not an approval issuer or resume authorization implementation. Existing legacy review gates remain unchanged. A crash between workflow creation and generic scope registration requires validated retry or operator diagnosis.

For another project, follow [generic onboarding](../projects/generic-onboarding.md): manually configure distinct registry/writer credentials, private `.env.projects` references, verified mappings and a separate restricted Windmill workspace. Apply the additive migration and register the project, then manually run the reusable connector. Keep Codex, external writes, schedules and production deployment disabled.
