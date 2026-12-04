"""Additive registry and future approval binding schema; no approval issuer."""
import os
from psycopg import sql


def setup(connection):
    connection.execute('''CREATE TABLE IF NOT EXISTS workflow.projects (
        project_id text PRIMARY KEY, principal_id text NOT NULL UNIQUE,
        token_digest text NOT NULL UNIQUE, config jsonb NOT NULL, UNIQUE(project_id,principal_id),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp())''')
    connection.execute('CREATE UNIQUE INDEX IF NOT EXISTS run_scope_identity ON workflow.runs(project_id,run_id,thread_id)')
    connection.execute('''CREATE TABLE IF NOT EXISTS workflow.run_scopes (
        project_id text NOT NULL REFERENCES workflow.projects(project_id),
        principal_id text NOT NULL, run_id text NOT NULL, thread_id text NOT NULL,
        operation text NOT NULL CHECK(operation='draft'),
        PRIMARY KEY(project_id,principal_id,run_id,operation), UNIQUE(thread_id),
        FOREIGN KEY(project_id,principal_id) REFERENCES workflow.projects(project_id,principal_id),
        FOREIGN KEY(project_id,run_id,thread_id) REFERENCES workflow.runs(project_id,run_id,thread_id))''')
    connection.execute('''CREATE TABLE IF NOT EXISTS workflow.scoped_approvals (
        approval_id text PRIMARY KEY, project_id text NOT NULL, principal_id text NOT NULL,
        run_id text NOT NULL, operation text NOT NULL, checkpoint_id text NOT NULL CHECK(length(checkpoint_id)>0),
        artifact_digest text NOT NULL CHECK(length(artifact_digest)=64),
        approver_id text NOT NULL CHECK(length(trim(approver_id))>0 AND approver_id<>principal_id),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        expires_at timestamptz NOT NULL CHECK(expires_at>created_at),
        FOREIGN KEY(project_id,principal_id,run_id,operation)
          REFERENCES workflow.run_scopes(project_id,principal_id,run_id,operation))''')
    connection.execute('GRANT SELECT ON workflow.projects, workflow.scoped_approvals TO sdlc_app')
    connection.execute('GRANT SELECT, INSERT ON workflow.run_scopes TO sdlc_app')
    password = os.environ.get('REGISTRY_DB_PASSWORD', '')
    if password:
        if not connection.execute("SELECT 1 FROM pg_roles WHERE rolname='sdlc_registry'").fetchone():
            connection.execute(sql.SQL('CREATE ROLE sdlc_registry LOGIN PASSWORD {}').format(sql.Literal(password)))
        connection.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO sdlc_registry').format(
            sql.Identifier(connection.info.dbname)))
        connection.execute('GRANT USAGE ON SCHEMA workflow TO sdlc_registry')
        connection.execute('GRANT SELECT, INSERT ON workflow.projects TO sdlc_registry')
