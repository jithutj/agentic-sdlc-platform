# Generic project registry

The generic control plane is `app/project_api.py`, `app/projects.py` and `app/linear.py`. It contains no pilot IDs, team keys, repository mappings or plaintext credentials. The original `/v1/intake` adapter and `windmill/red5_linear_dispatch.py` remain explicitly restricted RED-6 compatibility surfaces, with their original event digests and graph/checkpoints preserved. Their historical Docker evidence remains in [RED-6 validation](../development/red6-validation.md).

## Trust and API contracts

`POST /v2/projects` requires the independent `REGISTRY_ADMIN_TOKEN` as a Bearer token. A restricted `sdlc_registry` DB login can SELECT/INSERT registry entries only; it cannot change checkpoints or approvals. Registry entries are immutable: duplicate project, principal or token identities return 409. Only an administrator may assign ownership and service identity. Owners are administrator-attested identifiers, not an external human identity provider. Separate local reviewer subjects must use canonical verified identities; owner/originating-principal self-review is denied.

Each project declares `project_id`, `owner_id`, a unique `principal_id`, project-scoped `token_ref` and `credential_ref`, explicit `repositories`, `allowed_operations` (currently only `draft`), trusted `objective`, and an `issues` dictionary keyed by Linear identifier. Each issue binds organization/workspace UUID, team UUID/key, issue UUID and exact Linear project UUID or literal `none`. Missing/unmapped issues are denied; there is no wildcard or automatic issue discovery.

Project Bearer tokens authorize only their own project. Raw credentials never enter registry JSON: the platform stores a token digest and environment reference names. References must be exactly `PROJECT_<UPPERCASE_PROJECT_ID_WITH_HYPHENS_REPLACED_BY_UNDERSCORES>_TOKEN` and the corresponding `_LINEAR` name. References cannot select another project's namespace. Changing a referenced token invalidates the existing token; full rotation/revocation/reconfiguration requires a separately reviewed operator procedure. No registry update/delete or arbitrary secret-retrieval API is provided.

- `GET /v2/projects/{project_id}` returns that project's configuration only to its authorized principal.
- `POST /v2/intake` accepts only `project_id`, `issue_id`, `repository`, optional `operation: draft`, and an `Idempotency-Key` header. Client principal, approval, level, objective, credentials and provider overrides are forbidden.
- `GET /v2/projects/{project_id}/runs/{run_id}/{thread_id}` checks project token and immutable run scope before using existing checkpoint identity validation.
- `GET /v2/projects/{project_id}/approvals/{approval_id}` exposes only an owned scoped approval identifier, never another project's record. It does not issue or consume approvals.

FastAPI independently reads Linear using the registry's credential reference and verifies every identity component. Issue text is not fetched or executed. Windmill's generic connector is a manually invoked integration client, not an authorization authority. The fixed private URL cannot be overridden by job arguments. It resolves only `f/projects/<project_id>/intake_token`; it receives no registry administrator or database credential.

## Persistence and approval boundary

The existing run registry, `draft-review-v1` graph, PostgreSQL checkpoints and one-use internal resume gate remain in place. Registry intake adds immutable `run_scopes` binding project, principal, run, thread and operation. Event deduplication remains project/issue scoped; identical requests return the same run across reconnects/restarts. Conflicting contract/configuration/plan digests fail closed. Scope registration follows graph creation: a crash can leave an inaccessible incomplete registration; a validated retry may finish scope registration. There is no overwrite/reset or automatic resume.

`scoped_approvals` is now exact project/principal/run/operation/artifact metadata for the separate local human issuer, not an independent approval authority. The issuer atomically creates canonical `workflow.approvals` records plus scoped metadata and immutable review audit. Existing internal resume revalidates the human/session, project/run/thread/checkpoint, both digests, operation, expiry, membership and revocation before reserving the same `approval_uses` table. Standalone scoped rows still do not authorize resume. Intake and registry writer cannot insert/update approvals; only the separate restricted review role can insert human decisions. Existing pilot legacy fixtures remain compatible. Human API callers supply only an owned review view ID and approve/reject, never a reviewer ID or privilege override. See [human approval](human-approval.md) and [manual setup](../approval-quickstart.md).

SQL logins are trusted platform service accounts spanning projects; this is enforced application authorization, not adversarial SQL-client/RLS tenant isolation. Docker and DB administrators remain trusted. No Codex, repository writes, real model provider, schedules or production deployment is introduced.

## Migration and rollback

The existing `python -m app.migrate` adds registry/run-scope/future-approval tables and grants. If an operator configures `REGISTRY_DB_PASSWORD`, it also creates `sdlc_registry` once and grants only registry access. Existing passwords are not rotated. Never reuse the bootstrap/runtime password for this login. Runtime `sdlc_app` has SELECT-only registry/approval privileges and SELECT/INSERT run-scope privileges. The registry administrator token and writer password belong only to private intake, never Windmill or the loopback compatibility API.

Rollback stops use of v2 and runs the prior compatible application while retaining all additive tables, roles and volumes. Existing RED-5 and analyst graph versions remain valid. Do not drop data, reset volumes or silently rotate credentials. Generic records require compatible v2 code for access after rollback.

See [generic onboarding](../projects/generic-onboarding.md) for a second project and [quickstart](../quickstart.md) for the preserved RED-5 pilot.
