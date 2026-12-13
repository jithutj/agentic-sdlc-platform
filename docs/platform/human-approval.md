# Local human approval architecture and security

The current review service supersedes older statements that authenticated review issuance is entirely planned. It implements local human review only for generic registry-scoped A0/A1 planning drafts. Use [the approval quickstart](../approval-quickstart.md) as the single setup/manual-use guide. The existing v1 pilot, compatibility routes, graph versions and PostgreSQL data remain preserved.

## Ownership and authentication

Windmill owns manual integration jobs and receives no human password/session or new SQL credential. Intake independently authenticates project service tokens and authorizes Linear/repository mappings. The separate FastAPI application [review_app.py](../../app/review_app.py) authenticates human passwords and project memberships. LangGraph remains the sole workflow state/checkpoint owner. No review routes are mounted in `app.main` or exposed on the private intake listener.

Trusted local administration provisions unique usernames, canonical human subjects, salted password hashes and explicit project memberships. No HTTP caller can register a reviewer, claim a subject, grant membership or issue raw approval records. Self-review checks reject a subject matching the registered project owner or originating service principal. Identity verification and alias correctness are administrator responsibilities: local passwords do not establish an external identity provider, MFA or physical human presence. Administrators must not give the same human an alias to defeat independence checks.

Passwords use standard-library scrypt (`N=32768`, `r=8`, `p=3`, random 16-byte salt), matching an [OWASP scrypt configuration](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html). Two hash computations per process are allowed concurrently. PostgreSQL fixed-window counters limit eight login attempts per username and 40 globally per 15 minutes across processes/restarts. Errors do not reveal whether an account exists. There is no default user, service-token login or authentication fallback.

A successful login creates an opaque 256-bit random session token. Only its SHA-256 digest is stored; the cookie is HttpOnly and SameSite=Strict, with a fixed 30-minute expiry. CSRF tokens are session-bound. State-changing requests require the exact configured loopback Origin, JSON and the session CSRF header. Host checks prevent arbitrary Host/DNS rebinding; forwarded headers are ignored. HTTP cookies intentionally lack Secure for this loopback-only HTTP development service. Local processes and Docker/DB administrators remain trusted; TLS is required before any future remote use.

The review app bounds bodies to 4 KiB, redacts validation/driver errors and disables access logs. All responses use no-store, nosniff, no-referrer and a restrictive CSP. Artifacts render with `textContent`, never HTML interpretation. There is no CORS permission, embedded external script or writable tool endpoint.

## Existing approval authority, extended

Opening a pending run saves an immutable ten-minute `review_views` record binding authenticated human/session, project, originating principal, run, thread, exact pending checkpoint, full state digest, displayed artifact digest and operation `draft`. The view is evidence of what was shown, not approval or another workflow state store. The browser cannot replace those bindings; the decision body contains only a view ID and `approve`/`reject`.

Under the existing per-thread PostgreSQL advisory lock, issuance revalidates the live session, current membership, human independence and exact current interrupt/digests. It atomically inserts into **the existing `workflow.approvals`**, joined to existing `scoped_approvals`, and appends `issued` audit evidence. `approvals.human_review_id` uniquely references the view; `decision` is constrained to approve/reject. `scoped_approvals` supplies project/principal/run/operation/artifact metadata and does not authorize execution by itself. No second approval authority or replacement checkpoint store exists.

The existing `PersistentWorkflows.resume()` revalidates every binding and revocation at reservation, including active human membership/session and current artifact. Human-issued approvals can be consumed only through `sdlc_review`; intake's `sdlc_app` cannot issue or consume them. Legacy administrator-only checkpoint-bound records retain their old internal gate for compatibility/tests and are never accepted as caller-supplied human decisions.

`approval_uses` still reserves each approval exactly once before graph invocation. Human reservation and its audit event commit together. Concurrent and replay attempts fail closed. The existing review node receives a server-validated approval ID; approve preserves `human_reviewed`, reject adds terminal `human_rejected`. Existing graph version labels and old approval commands remain compatible. Neither branch invokes a tool or grants A2/A3 authority.

The canonical approval expires after at most five minutes and no later than the displayed view. Revocation is append-only and checked before reservation. The authenticated issuing reviewer can revoke an issued, unused decision through `POST /api/revocations`; it is mainly useful for an interrupted issuance path, because ordinary approve/reject validates and resumes in one request. Consumed approvals cannot be revoked or undone. Project membership/account revocation also blocks outstanding views and decisions. There is no raw public resume endpoint.

## Persistence, audit and failure semantics

All human identities, session digests/revocations, memberships, views, approval metadata, one-use reservations and audit evidence live in the same PostgreSQL platform database/named volume as the existing checkpoints. Windmill retains only its integration/job state. `review_audit` appends successful login, provisioning/membership changes, displayed-view binding, issued decision, reservation, completion and revocation evidence. Issued evidence includes project/run/thread/principal, operation, checkpoint, state/artifact digests, authenticated subject and expiry, without storing passwords, session tokens or a duplicate raw artifact. Runtime cannot update/delete audit, views, canonical/scoped approvals or reservations. This is role-enforced append-only evidence, not cryptographic tamper proof against trusted database administrators or a general platform audit service.

As before, graph checkpoint writes and all approval lifecycle writes are not one atomic distributed transaction. A crash after issuance can leave an unused decision; a crash after reservation consumes it even if the graph has not completed. No automatic replay occurs. Inspect the saved graph state and audit. If still pending and valid, a human must explicitly reopen and decide on a fresh view; otherwise escalate recovery to a trusted operator. If the graph finished but completion audit failed, the reservation and persisted checkpoint remain authoritative evidence; the API may return 503. Rejection ends the run; automatic rework is not implemented.

## SQL and Docker boundaries

The additive migration creates `sdlc_review` only when a distinct `REVIEW_DB_PASSWORD` is configured. It can read scoped registry/state/human records, write checkpoints needed by existing resume, insert decisions/evidence/sessions and update only login-limit counters. It cannot modify identities/memberships/registry, create schema, read checkpoint migrations or connect to Windmill's database. `sdlc_app` receives only the new metadata column privileges needed to preserve the old resume query; it cannot read password hashes or CSRF tokens or insert approvals. `sdlc_registry` retains its prior registry-only access.

The review container receives only its own SQL login and non-secret origin settings. It publishes `127.0.0.1:8002` by default, joins the platform DB network and the existing `local_api` loopback-publishing bridge, and shares no worker/control/egress network. The compatibility API shares only the publishing/DB networks; it receives no reviewer credential or review SQL password. Runtime stays non-root, read-only, cap-dropped, no-new-privileges, with health/dependency/resource limits. The opt-in `reviewer-admin` command container uses bootstrap credentials solely for explicit local provisioning; no long-running human/intake/worker server receives them. No host Docker socket or agent runner is added.

## API surface

| Endpoint | Authority and behavior |
| --- | --- |
| `POST /api/login` | Human username/password, exact Origin, persistent rate limits |
| `GET /api/session` | Valid opaque session; own identity, CSRF and authorized projects |
| `POST /api/logout` | Session + CSRF; append session revocation |
| `GET /api/runs?project_id=...` | Current authorized independent reviewer; up to 50 recent scoped runs |
| `POST /api/views` | Session + CSRF; exact project/run/thread, saved artifact and pending view |
| `POST /api/decisions` | Session + CSRF; owned unexpired view and approve/reject only; issue + validated resume |
| `POST /api/revocations` | Session + CSRF; issuer's unused approval only |

## Rollout and rollback

Migration is additive/idempotent. No existing approval, event, role password, volume or graph version is deleted/reset. Legacy null human bindings retain approve defaults; newly issued human records require the extended gate. Stop the new review service before rolling back binaries. Keep all additive tables/roles/columns and volumes. Old code does not understand rejection semantics or human binding checks; do not use an old internal resume implementation to consume new human records. New terminal rejected runs remain retained and require compatible code for human review access.

Verified behavior and remaining simulation boundaries are recorded in [approval validation](../development/human-approval-validation.md). SSO/MFA, identity federation, account/password recovery, retention, pagination, broader authorization/audit, DB RLS tenancy, robust crash repair, external tools and production readiness remain outside this implementation.
