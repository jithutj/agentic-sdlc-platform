# Configure another project without editing platform source

This is the onboarding source for generic v2 projects. The [quickstart](../quickstart.md) remains the restricted RED-5 example; its six pilot variables are not global defaults for generic projects.

1. Generate distinct local `REGISTRY_ADMIN_TOKEN` (at least 32 characters) and `REGISTRY_DB_PASSWORD` manually in private `.env`. Do not reuse database, provider or project credentials. Existing stacks require the additive migration before the new routes can be used. Compose v2.24+ is required for the optional project env file.
2. Create a private, ignored `.env.projects` file and restrict it with `chmod 600 .env.projects`. For project `example`, add `PROJECT_EXAMPLE_TOKEN` (a new random service token, at least 32 characters) and `PROJECT_EXAMPLE_LINEAR` (a manually configured read-only Linear key restricted to the intended team). Do not paste secret values into commands, registry JSON, chat or job arguments. Compose passes this file only to private intake; it does not automatically create credentials.
3. Run `python3 scripts/setup_review.py` once to prepare the separate review SQL secret without printing it. Build the local images, run the additive migration, then recreate intake using your reviewed configuration. Commands are operator actions, not steps executed automatically by registration:

   ```bash
   docker compose build api intake review migrate reviewer-admin
   docker compose up -d --wait db
   docker compose run --rm migrate
   docker compose up -d --wait
   ```

4. Write a local non-secret registration JSON file using the shape below. Replace all synthetic UUIDs/repository/identities with independently verified project mappings. `none` requires an unassigned Linear project. The registry does not trust issue-description instructions.

   ```json
   {
     "project_id": "example",
     "owner_id": "verified-owner",
     "principal_id": "example-connector",
     "token_ref": "PROJECT_EXAMPLE_TOKEN",
     "credential_ref": "PROJECT_EXAMPLE_LINEAR",
     "repositories": ["example-org/example-repo"],
     "allowed_operations": ["draft"],
     "issues": {
       "EX-1": {
         "workspace_id": "00000000-0000-0000-0000-000000000001",
         "team_id": "00000000-0000-0000-0000-000000000002",
         "team_key": "EX",
         "issue_uuid": "00000000-0000-0000-0000-000000000003",
         "linear_project_id": "none"
       }
     },
     "objective": "Prepare a scoped local implementation plan for independent human review."
   }
   ```

5. Submit it from the private intake container with the registry administrator credential loaded from its environment. This keeps the credential out of command arguments and terminal output. Example, with the local file `project.json`:

   ```bash
   docker compose exec -T intake python -c 'import json,os,sys,urllib.request; data=sys.stdin.buffer.read(); req=urllib.request.Request("http://127.0.0.1:8000/v2/projects",data=data,headers={"Content-Type":"application/json","Authorization":"Bearer "+os.environ["REGISTRY_ADMIN_TOKEN"]}); print(json.load(urllib.request.urlopen(req))["status"])' < project.json
   ```

   Expected: `registered`. A repeat returns HTTP 409; this is immutable provisioning, not an upsert. Authentication failures are 401; project/issue/repository authorization failures are 403; schema errors are redacted 422; unavailable configuration/DB/Linear errors are redacted 503. Never grant the administrator token to Windmill or a model.
6. Use a separate restricted Windmill workspace for each project, with access limited to that project's trusted operator. In that workspace, create folder `projects` and secret variable `f/projects/example/intake_token` matching `PROJECT_EXAMPLE_TOKEN`. Save the entire `windmill/issue_dispatch.py` as a Python script, preserve its SDK requirements header and wait for the dependency lock. Keep it manual-only. Run with `project_id=example`, `issue_id=EX-1`, `repository=example-org/example-repo`.
7. Expect `awaiting_human_review`, server-generated run/thread IDs and false execution/write flags. Repeat unchanged to verify the same IDs. This proves configured live access only after observing the actual successful job; synthetic tests alone do not prove it. Existing pilot preflight checks only legacy pilot settings, not v2 registry credentials or this workspace.

For a third project, use a distinct project ID, principal, token namespace, independently verified issue bindings, scoped Linear key and Windmill secret path. No generic source edit is needed. Project owners must be verified by the registry administrator; the independent local human review service has its own accounts and memberships; registry/service tokens do not authenticate humans.

Daily operation reuses the registered configuration and existing Windmill secret. Start the local stack, then invoke the reviewed connector manually. Do not re-register, reset idempotency events, add triggers or invoke protected tools to force progress. See [registry security and lifecycle](../platform/project-registry.md) before credential rotation or registry changes.

```bash
docker compose up -d --wait
```

If onboarding an existing v1 pilot through v2, use a distinct internal registry project ID. The original project/issue event already has an immutable payload and trusted-configuration digest; changing its contract must fail closed. A separate registry ID preserves that evidence without overwriting events or checkpoints. The external Linear issue and repository can remain unchanged when independently authorized by the administrator. See the [Redeeming Light onboarding record](redeeming-light/generic-onboarding.md) for the verified local example.

For an actual human planning decision, follow the single [approval quickstart](../approval-quickstart.md). Provision an independent human with explicit membership in this registered project, then review its v2-scoped run. Windmill/service credentials never issue human decisions.
