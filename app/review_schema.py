"""Additive human identity and evidence; workflow.approvals remains authoritative."""
import os
from psycopg import sql


def setup(connection):
    connection.execute('''CREATE TABLE IF NOT EXISTS workflow.reviewers (
        reviewer_id text PRIMARY KEY, username text NOT NULL UNIQUE,
        subject text NOT NULL UNIQUE, password_hash text NOT NULL,
        active boolean NOT NULL DEFAULT true,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp())''')
    connection.execute('''CREATE TABLE IF NOT EXISTS workflow.reviewer_projects (
        reviewer_id text NOT NULL REFERENCES workflow.reviewers,
        project_id text NOT NULL REFERENCES workflow.projects,
        active boolean NOT NULL DEFAULT true, PRIMARY KEY(reviewer_id,project_id))''')
    connection.execute('''CREATE TABLE IF NOT EXISTS workflow.review_sessions (
        token_digest text PRIMARY KEY, reviewer_id text NOT NULL REFERENCES workflow.reviewers,
        csrf text NOT NULL, expires_at timestamptz NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp())''')
    connection.execute('''CREATE TABLE IF NOT EXISTS workflow.review_session_revocations (
        token_digest text PRIMARY KEY REFERENCES workflow.review_sessions,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp())''')
    connection.execute('''CREATE TABLE IF NOT EXISTS workflow.review_login_limits (
        bucket text PRIMARY KEY, attempts integer NOT NULL, window_start timestamptz NOT NULL)''')
    connection.execute('''CREATE TABLE IF NOT EXISTS workflow.review_views (
        view_id text PRIMARY KEY, reviewer_id text NOT NULL REFERENCES workflow.reviewers,
        session_digest text NOT NULL REFERENCES workflow.review_sessions(token_digest),
        project_id text NOT NULL, principal_id text NOT NULL, run_id text NOT NULL,
        thread_id text NOT NULL, operation text NOT NULL CHECK(operation='draft'),
        checkpoint_id text NOT NULL, state_digest text NOT NULL, artifact_digest text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(), expires_at timestamptz NOT NULL,
        FOREIGN KEY(project_id,principal_id,run_id,operation)
          REFERENCES workflow.run_scopes(project_id,principal_id,run_id,operation),
        FOREIGN KEY(project_id,run_id,thread_id)
          REFERENCES workflow.runs(project_id,run_id,thread_id))''')
    # Legacy records retain their original approve semantics. Human records use
    # the SAME authority/reservation tables, joined to exact project evidence.
    connection.execute("ALTER TABLE workflow.approvals ADD COLUMN IF NOT EXISTS decision text NOT NULL DEFAULT 'approve' CHECK(decision IN ('approve','reject'))")
    connection.execute('''ALTER TABLE workflow.approvals ADD COLUMN IF NOT EXISTS
        human_review_id text UNIQUE REFERENCES workflow.review_views(view_id)''')
    connection.execute('''CREATE TABLE IF NOT EXISTS workflow.approval_revocations (
        approval_id text PRIMARY KEY REFERENCES workflow.approvals,
        reviewer_id text NOT NULL REFERENCES workflow.reviewers,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp())''')
    connection.execute('''CREATE TABLE IF NOT EXISTS workflow.review_audit (
        audit_id bigserial PRIMARY KEY, event text NOT NULL, reviewer_id text NOT NULL,
        project_id text, approval_id text REFERENCES workflow.approvals,
        evidence jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp())''')
    connection.execute('GRANT SELECT ON workflow.review_views, workflow.reviewer_projects, workflow.approval_revocations TO sdlc_app')
    connection.execute('GRANT SELECT(reviewer_id,subject,active) ON workflow.reviewers TO sdlc_app')
    connection.execute('GRANT SELECT(token_digest,reviewer_id,expires_at) ON workflow.review_sessions TO sdlc_app')
    connection.execute('GRANT SELECT ON workflow.review_session_revocations TO sdlc_app')
    password = os.environ.get('REVIEW_DB_PASSWORD', '')
    if not password:
        return
    if len(password) < 32 or password in (os.environ.get('DB_PASSWORD'), os.environ.get('APP_DB_PASSWORD'), os.environ.get('REGISTRY_DB_PASSWORD')):
        raise ValueError('Distinct review database credential required')
    if not connection.execute("SELECT 1 FROM pg_roles WHERE rolname='sdlc_review'").fetchone():
        connection.execute(sql.SQL('CREATE ROLE sdlc_review LOGIN PASSWORD {}').format(sql.Literal(password)))
    connection.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO sdlc_review').format(sql.Identifier(connection.info.dbname)))
    connection.execute('GRANT USAGE ON SCHEMA workflow TO sdlc_review')
    connection.execute('''GRANT SELECT ON workflow.runs,workflow.projects,workflow.run_scopes,
        workflow.approvals,workflow.scoped_approvals,workflow.approval_uses,
        workflow.reviewers,workflow.reviewer_projects,workflow.review_sessions,
        workflow.review_session_revocations,workflow.review_login_limits,workflow.review_views,
        workflow.approval_revocations,workflow.review_audit TO sdlc_review''')
    connection.execute('''GRANT INSERT ON workflow.approvals,workflow.scoped_approvals,
        workflow.approval_uses,workflow.review_sessions,workflow.review_session_revocations,
        workflow.review_views,workflow.approval_revocations,workflow.review_audit TO sdlc_review''')
    connection.execute('GRANT USAGE ON SEQUENCE workflow.review_audit_audit_id_seq TO sdlc_review')
    connection.execute('GRANT SELECT,INSERT,UPDATE ON workflow.review_login_limits TO sdlc_review')
    connection.execute('''GRANT SELECT,INSERT,UPDATE ON workflow.checkpoints,
        workflow.checkpoint_blobs,workflow.checkpoint_writes TO sdlc_review''')
