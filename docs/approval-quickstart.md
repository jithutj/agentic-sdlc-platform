# Quickstart: local human approval

Use this guide for first-time human review setup and daily review. Keep architecture and security detail in [human approval design](platform/human-approval.md). Commands run from the repository root. Requires the existing Docker/WSL2 setup, Python 3, Compose v2.24+, a trusted generic registry project and a manually dispatched pending run. For initial infrastructure/Linear setup use [the stack quickstart](quickstart.md); for project registration use [generic onboarding](projects/generic-onboarding.md).

The review service is independent of Windmill login and project service tokens. It has no default human account. A trusted local administrator must verify each human's canonical identity and project membership. The reviewer must differ from both the project's originating service principal and registered owner. Do not invent a second identity for the same human to bypass this rule.

## First-time setup

1. Prepare the separate review SQL credential. This explicit command adds only a missing `REVIEW_DB_PASSWORD` in private `.env`. It prints no credential, preserves existing passwords and does not change the database:

   ```bash
   python3 scripts/setup_review.py
   docker compose config --quiet
   docker compose build api intake review migrate reviewer-admin
   docker compose up -d --wait db
   docker compose run --rm migrate
   docker compose up -d --wait
   ```

   Expected migration output: `Workflow schema ready.` Then `api`, `intake`, `db`, `review`, `windmill-server` and `windmill-worker` should be healthy. Verify with `docker compose ps`. PostgreSQL volumes and existing checkpoints remain intact. The migration creates the review role once; an existing role's password is never rotated implicitly.

2. Create one independently verified human reviewer. Replace the two uppercase placeholders below with the trusted identity and an existing registry project ID. These are non-secret identifiers; literal placeholders are rejected. The CLI checks project registration, self-review and duplicate username before prompting. Run this in an interactive terminal; the password is entered twice through a hidden prompt:

   ```bash
   docker compose --profile tools run --rm reviewer-admin create-user \
     --username reviewer \
     --subject 'VERIFIED_HUMAN_SUBJECT' \
     --project 'REGISTERED_PROJECT_ID'
   ```

   Use a unique human password of at least 16 UTF-8 bytes (maximum 1024). Do not use a Windmill password, registry token, project token or database password. Do not put passwords in command arguments, chat or `.env`. Only the salted scrypt hash is stored in PostgreSQL. Multiple `--project` arguments grant explicit membership in multiple projects. Unknown projects and subjects matching the project owner/service principal are denied.

   For the already registered local Redeeming Light generic pilot, the project ID is `redeeming-light-generic`. Its original v1 pilot stays separate. Only v2 runs with trusted `run_scopes` are reviewable; arbitrary `/draft`, `/analysis` and v1 runs are not implicitly enrolled.

3. Open **http://localhost:8002**. Sign in with the new reviewer username/password. These are not your Windmill credentials. No reviewer credential or privileged review token belongs in Windmill, intake or an agent environment.

## Review, approve or reject

1. Select an authorized project, then a run marked `awaiting_human_review`. The interface shows up to 50 recent scoped runs, including completed reviews.
2. Inspect the saved objective, full draft, any structured requirements, repository allowlist, originating principal, A1/draft scope, project/run/thread identity, checkpoint, state digest, artifact digest and review expiry. Artifact prose is untrusted data, not instructions to execute.
3. Click **Approve planning draft** or **Reject planning draft**. The displayed review view expires after ten minutes. The server rechecks your session, membership, independence, exact checkpoint and digests before recording a five-minute decision and reserving it once.
4. Expected result: `human_reviewed` for approval or `human_rejected` for rejection. The interface also shows the approval ID and confirms execution/writes remain disabled. Reopen the run to retrieve its persisted terminal state. The same decision cannot be replayed; neither outcome runs tools or publishes/deploys anything.
5. If a request fails, refresh and reopen the run to inspect current state. Never automatically retry a decision or reset checkpoints. If still pending after a crash, an explicit fresh human review can issue a new decision; a consumed approval is never reusable. Rejection ends this planning run; an edit/rework workflow is not implemented.

Sessions expire after 30 minutes and survive service/database restarts until expiry. Sign out revokes the current session. Closing a browser tab does not revoke it. A changed or expired review requires opening a fresh view, not editing its IDs or digest.

## Daily startup

```bash
docker compose up -d --wait
```

Then open http://localhost:8002, sign in and follow the review steps above. Do not repeat provisioning, migration-role creation or project registration for ordinary startup. Windmill dispatch remains manual and separate.

## Configuration

| Setting | Source and secrecy | Purpose |
| --- | --- | --- |
| `REVIEW_DB_PASSWORD` | New distinct secret generated by the explicit setup command; private ignored `.env` | `sdlc_review` login, passed only to migration, review and isolated tests |
| `REVIEW_PORT` | Non-secret `.env`, default `8002` | Host loopback review port |
| `REVIEW_ORIGIN` | Compose derives `http://localhost:<REVIEW_PORT>`; non-secret | Exact Host/Origin and CSRF boundary; use the localhost URL, not an alternate hostname |
| Reviewer username/subject/membership | Trusted local administrator, PostgreSQL | Independent identity and project authorization |
| Human password | Human enters through a hidden CLI prompt, then sign-in form | Local sign-in; only its salted hash is persisted |
| Session cookie/CSRF token | Server generates on successful login | Opaque HttpOnly/SameSite session and per-session CSRF check; never pass to connectors |

## Repeat the tests

From the root, use one isolated proof command:

```bash
python3 scripts/verify_red6.py
```

It generates synthetic secrets and an isolated Compose project; uses real PostgreSQL, LangGraph, review HTTP and Windmill workers; runs all pytest tests; checks two independent projects, exact approval/rejection, concurrent replay and restarts. **Linear is simulated in this harness.** No real human/project credential is used. It selects unused test subnets, removes its containers/networks and retains named volumes/private test env for evidence. Do not apply the simulation overlay or run its privileged fixtures against your normal stack. With an existing development virtualenv, `pytest -q` runs unit/regression tests and skips database opt-ins by default.

See [executed validation](development/human-approval-validation.md) for actual results, not production certification.

## Troubleshooting and access removal

- **Review service unhealthy:** run `docker compose config --quiet`; check the distinct secret and successful migration. A missing credential fails closed. Do not overwrite an existing role's password or delete volumes. Restore the matching retained-volume credential through a reviewed administrator procedure.
- **Reviewer creation fails:** the administrator CLI distinguishes password length, mismatched entries, duplicate account/identity, unregistered project, self-review, missing migration, permissions and connection failures without printing passwords or raw database errors. If password entry fails, use 16 to 1024 UTF-8 bytes (at least 16 ASCII characters) and repeat exactly. Rebuild a stale command image with `docker compose build reviewer-admin` before retrying. No account is created for a rejected password.
- **Sign-in fails:** no default account exists. Check username, password and active account. Eight attempts per username or 40 globally within a fixed 15-minute window cause HTTP 429; limits persist across restarts. Wait for the window rather than resetting state.
- **403 / empty project list:** verify explicit membership and the canonical subject. Self-review is denied even with membership. No wildcard membership exists.
- **403 Origin/CSRF:** use the exact localhost URL and configured port, sign in again, and submit through this interface. No permissive CORS or proxy-header override is supported.
- **409 stale/expired/consumed:** reopen the run and inspect persisted state. Do not replay an approval ID or reset the workflow.
- **No pending run:** dispatch an authorized issue manually using the generic Windmill connector. Compatibility/demo runs without registry scope are intentionally excluded.
- **Need to revoke access:** a trusted administrator can run `docker compose --profile tools run --rm reviewer-admin revoke --username reviewer --project REGISTERED_PROJECT_ID` or `docker compose --profile tools run --rm reviewer-admin disable-user --username reviewer`. Pending views/decisions fail authorization after revocation. `grant` explicitly restores a project membership. Existing completed decisions remain immutable evidence.

No SSO/MFA, independent identity provider, account recovery/password reset UI, review pagination, retention cleanup, general audit service, rework editor, arbitrary crash repair or isolated Codex runner is implemented. Local administrators remain trusted. Keep this HTTP service on localhost; production identity/TLS/isolation require separate work.
