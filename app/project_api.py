"""Registry-backed generic A1 API. Service identity is not human approval."""
import hmac
import os
import re
from typing import Literal

import psycopg
from fastapi import APIRouter, Header, HTTPException
from .projects import Project, Strict, authorized, provision, registry_writer
from .linear import verify
from .integration_http import ScopeDenied, IntegrationUnavailable
from .workflow_store import open_workflows, WorkflowConflict, WorkflowStateError

router = APIRouter(prefix='/v2')


def bearer(value):
    if not value or not value.startswith('Bearer ') or len(value[7:]) < 32:
        raise HTTPException(401, 'Unauthorized')
    return value[7:]


@router.post('/projects')
def register(project: Project, authorization: str | None = Header(default=None)):
    token = bearer(authorization)
    expected = os.environ.get('REGISTRY_ADMIN_TOKEN', '')
    if len(expected) < 32 or not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(401, 'Unauthorized')
    try:
        with registry_writer() as connection:
            provision(connection, project)
        return {'project_id': project.project_id, 'status': 'registered'}
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, 'Registry identity already exists') from None
    except (psycopg.Error, ValueError, IntegrationUnavailable):
        raise HTTPException(503, 'Registry unavailable') from None


class Dispatch(Strict):
    project_id: str
    issue_id: str
    repository: str
    operation: Literal['draft'] = 'draft'


@router.post('/intake')
def intake(task: Dispatch, authorization: str | None = Header(default=None),
           idempotency_key: str | None = Header(default=None)):
    token = bearer(authorization)
    if not idempotency_key or not re.fullmatch(r'[A-Za-z0-9_.:-]{8,128}', idempotency_key):
        raise HTTPException(400, 'Invalid idempotency key')
    try:
        if os.environ.get('WORKFLOW_PERSISTENCE') != 'postgres':
            raise IntegrationUnavailable
        with open_workflows() as workflows:
            project = authorized(workflows.connection, task.project_id, token)
            if (task.issue_id not in project.issues or task.repository not in project.repositories
                    or task.operation not in project.allowed_operations):
                raise ScopeDenied
            binding = project.issues[task.issue_id].model_dump()
            verify(os.environ.get(project.credential_ref, ''), task.issue_id, binding)
            planning = {'objective': project.objective, 'execution_plan': ['Prepare a scoped local planning draft.'],
                        'qa_plan': ['Independent review required; execution and publication remain disabled.']}
            payload = task.model_dump() | {'objective': project.objective}
            with workflows._locked('intake:' + task.project_id + ':' + task.issue_id):
                result = workflows.intake(payload, idempotency_key,
                                          {'registry': project.model_dump()}, planning=planning)
                workflows.connection.execute('''INSERT INTO workflow.run_scopes
                    (project_id,principal_id,run_id,thread_id,operation) VALUES (%s,%s,%s,%s,%s)
                    ON CONFLICT DO NOTHING''',
                    (task.project_id, project.principal_id, result['run_id'], result['thread_id'], task.operation))
            return result
    except ScopeDenied:
        raise HTTPException(403, 'Project access denied') from None
    except WorkflowConflict:
        raise HTTPException(409, 'Conflicting intake') from None
    except (IntegrationUnavailable, ValueError, psycopg.Error, WorkflowStateError):
        raise HTTPException(503, 'Workflow unavailable') from None


@router.get('/projects/{project_id}')
@router.get('/projects/{project_id}/runs/{run_id}/{thread_id}')
@router.get('/projects/{project_id}/approvals/{approval_id}')
def read(project_id: str, run_id: str | None = None, thread_id: str | None = None,
         approval_id: str | None = None, authorization: str | None = Header(default=None)):
    token = bearer(authorization)
    try:
        with open_workflows() as workflows:
            project = authorized(workflows.connection, project_id, token)
            if approval_id is not None:
                row = workflows.connection.execute('''SELECT approval_id FROM workflow.scoped_approvals
                    WHERE project_id=%s AND principal_id=%s AND approval_id=%s''',
                    (project_id, project.principal_id, approval_id)).fetchone()
                if not row:
                    raise HTTPException(404, 'Not found')
                return row
            if run_id is not None:
                row = workflows.connection.execute('''SELECT 1 FROM workflow.run_scopes
                    WHERE project_id=%s AND principal_id=%s AND run_id=%s AND thread_id=%s''',
                    (project_id, project.principal_id, run_id, thread_id)).fetchone()
                if not row:
                    raise HTTPException(404, 'Not found')
                return workflows.read(project_id, run_id, thread_id)
            return project.model_dump()
    except ScopeDenied:
        raise HTTPException(403, 'Project access denied') from None
    except (ValueError, psycopg.Error, WorkflowStateError):
        raise HTTPException(503, 'Registry unavailable') from None
