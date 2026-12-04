# Redeeming Light generic registry onboarding

This project-specific operator record supplements the [generic onboarding guide](../generic-onboarding.md). It does not change the original [RED-5 pilot](pilot.md) or authorize repository writes.

## Local configuration

On 2026-12-02, the operator selected the existing Redeeming Light pilot and explicitly authorized generating distinct local registry-administrator, registry-writer and project-service secrets. Existing database passwords and v1 pilot credentials were preserved. The existing read-only Linear key was reused only for this project's private credential reference.

The generic registry project ID is `redeeming-light-generic`, with principal `redeeming-light-generic-connector`. The original v1 platform project remains `redeeming-light`. These distinct internal IDs preserve the original immutable intake event; they refer to the same external pilot issue and repository, not separate external projects.

Read-only connected Linear inspection reconfirmed the workspace, RED team, RED-5 issue UUID and unassigned Linear project. The operator's connected account was checked before administrator-attested owner registration. The owner identity and exact registration manifest remain in private ignored `.env.registry.json`; they are not included in source or container images.

| Setting | Local location | Purpose |
| --- | --- | --- |
| `REGISTRY_ADMIN_TOKEN` | `.env` | Authenticate local registry provisioning; never give to Windmill |
| `REGISTRY_DB_PASSWORD` | `.env` | Restricted `sdlc_registry` database login |
| `PROJECT_REDEEMING_LIGHT_GENERIC_TOKEN` | `.env.projects` | Authenticate this project's v2 requests |
| `PROJECT_REDEEMING_LIGHT_GENERIC_LINEAR` | `.env.projects` | Existing project-scoped read-only Linear key |
| `f/projects/redeeming-light-generic/intake_token` | Restricted `redeeming-light-generic` Windmill workspace | Configured secret matching the project-service token |
| `WINDMILL_LOCAL_ADMIN_EMAIL` | `.env` | Non-secret local Windmill login name |
| `WINDMILL_LOCAL_ADMIN_PASSWORD` | `.env` | Secret local Windmill password; replaced bootstrap password with operator approval |

The four registry/project environment values and local Windmill password are secrets. Local environment files and registration manifest have mode `600` and are ignored by Git. Only private intake receives `.env.projects`; local Windmill login settings are operator records, not service environment inputs. The authenticated registry API accepted the manifest and returned `registered`; do not register it again or rotate credentials merely to retry a job.

## Verified behavior

The additive migration completed. The normal local stack started healthy using retained volumes. A manual authenticated v2 request independently verified live Linear identity and returned:

```json
{
  "run_id": "ef7ded53-8f7a-4fcf-acf2-1961a0ee7253",
  "thread_id": "20ac848d-aa34-4590-a8d0-c986c8e26a59",
  "status": "awaiting_human_review",
  "codex_executed": false,
  "git_write_performed": false
}
```

An immediate retry returned identical IDs. An authenticated project-scoped state read succeeded. PostgreSQL, API and intake were restarted; fingerprints of all run rows, intake events and all three LangGraph checkpoint tables remained identical. Another live request after restart returned the same IDs and review state. No workflow was resumed.

The existing pilot's `python3 scripts/setup_check.py --workspace redeeming-light-sdlc` passed. The unchanged v1 connector's dispatch function also replayed successfully against live Linear and private intake, preserving its original run/thread IDs and review state. Final workflow/checkpoint fingerprints remained unchanged. That preflight checks v1 configuration, not generic Windmill workspace setup. At this initial stage, generic worker execution remained unverified; the subsequent checks below close that gap.

## Windmill onboarding completed on 2026-12-04

Normal local bootstrap login succeeded. After explicit operator approval, the bootstrap password was replaced through the authenticated API with a random password saved privately in `.env`. New-password login succeeded; the old password was rejected with HTTP 400. No password hash, stored token or database row was modified to bypass authentication. Database passwords and pilot service credentials remained unchanged.

A temporary API token was created with a one-hour expiration and the new workspace binding. It successfully accessed that workspace and was rejected by the original pilot workspace. Both the temporary API token and task login sessions were revoked after setup, with rejection verified; `WINDMILL_ONBOARDING_TOKEN` and the private session file were removed. The new local login remains in `.env`. These operations used the [supported Windmill 1.875.0 APIs](https://raw.githubusercontent.com/windmill-labs/windmill/v1.875.0/backend/windmill-api/openapi.yaml).

Workspace `redeeming-light-generic` has one trusted operator member. Folder `projects` has only that operator as owner and in its permission map. The project-service secret is configured; no registry-administrator token or Linear key was copied into the workspace. The saved [reusable connector](../../../windmill/issue_dispatch.py) at `f/projects/issue_dispatch` exactly matches repository source, including its SDK requirements header. Its dependency lock completed before execution.

Two manually invoked real worker jobs succeeded against live read-only Linear and private v2 intake:

| Job | Windmill job ID |
| --- | --- |
| Initial manual verification | `01a24058-b2ea-f504-eeb1-b07ae3a0dbae` |
| Idempotent manual replay | `01a24058-baff-8000-ccee-0e13057f2a3f` |

Both returned the exact existing run/thread IDs and result above. Saved script hash: `12f48e812ed0f895`; source SHA-256: `ac8fdb73e31d7b5aedbb50ac7f044141dcbac423b6c0830e3bfdf79d5f8fd116`. Script trigger metadata showed no schedule and zero counts for every trigger type, including GitHub, webhooks and HTTP routes. Platform run/event/checkpoint fingerprints still matched the preserved onboarding baseline. The original pilot workspace and connector were not changed.

This proves a local live connector handoff and durable replay. It does not establish production readiness, human approval issuance, adversarial worker isolation or RED-5 implementation.

## Normal manual use

1. Start the existing local stack:

   ```bash
   docker compose up -d --wait
   ```

2. Open the local Windmill UI at the configured port (default `http://localhost:8001`). Log in using `WINDMILL_LOCAL_ADMIN_EMAIL` and `WINDMILL_LOCAL_ADMIN_PASSWORD` from private `.env`; use your editor, not commands that print credentials.
3. Select workspace `redeeming-light-generic` and script `f/projects/issue_dispatch`. No first-time workspace, variable or script configuration remains.
4. Run manually with these arguments:

   ```json
   {"project_id":"redeeming-light-generic","issue_id":"RED-5","repository":"jithutj/redeeminglight"}
   ```

5. Expect the exact run/thread IDs and review status above, with both execution/write flags false. Repeat unchanged and verify those IDs again.

Normal daily startup is `docker compose up -d --wait`, followed by a manual script run. Keep schedules, automatic triggers, Codex execution, GitHub writes and production deployment disabled. A review interrupt is not approval issuance or RED-5 completion.
