"""Immutable trusted registry with separate writer and runtime credentials."""
import hashlib
import os
from contextlib import contextmanager
from typing import Literal
from uuid import UUID

import psycopg
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .workflow_store import workflow_parameters
from .integration_http import ScopeDenied, IntegrationUnavailable


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)


class Binding(Strict):
    workspace_id: str
    team_id: str
    team_key: str = Field(pattern=r'^[A-Z][A-Z0-9]{0,15}$')
    issue_uuid: str
    linear_project_id: str

    @model_validator(mode='after')
    def valid_ids(self):
        for key in ('workspace_id', 'team_id', 'issue_uuid', 'linear_project_id'):
            value = getattr(self, key)
            if key == 'linear_project_id' and value == 'none':
                continue
            if str(UUID(value)) != value:
                raise ValueError('Canonical UUID required')
        return self


class Project(Strict):
    project_id: str = Field(pattern=r'^[a-z][a-z0-9-]{0,63}$')
    owner_id: str = Field(min_length=1, max_length=128)
    principal_id: str = Field(min_length=1, max_length=128)
    token_ref: str = Field(pattern=r'^PROJECT_[A-Z0-9_]+$')
    credential_ref: str = Field(pattern=r'^PROJECT_[A-Z0-9_]+$')
    repositories: list[str] = Field(min_length=1, max_length=16)
    allowed_operations: list[Literal['draft']] = Field(min_length=1, max_length=1)
    issues: dict[str, Binding] = Field(min_length=1, max_length=64)
    objective: str = Field(min_length=10, max_length=1000)

    @model_validator(mode='after')
    def scoped_refs(self):
        import re
        if any(not v.strip() or '\x00' in v for v in (self.owner_id, self.principal_id, self.objective)):
            raise ValueError('Nonblank identities and objective required')
        prefix = 'PROJECT_' + self.project_id.upper().replace('-', '_') + '_'
        if (self.token_ref != prefix + 'TOKEN' or self.credential_ref != prefix + 'LINEAR'
                or self.token_ref == self.credential_ref):
            raise ValueError('Project-scoped distinct credential references required')
        if any(not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', r) for r in self.repositories):
            raise ValueError('Invalid repository')
        if any(not re.fullmatch(r'[A-Z][A-Z0-9]{0,15}-[1-9][0-9]*', i) or
               i.split('-')[0] != b.team_key for i,b in self.issues.items()):
            raise ValueError('Issue/team mapping invalid')
        return self


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


@contextmanager
def registry_writer():
    params = workflow_parameters()
    params.update(user='sdlc_registry', password=os.environ.get('REGISTRY_DB_PASSWORD', ''))
    if not params['password']:
        raise IntegrationUnavailable
    with psycopg.connect(**params, autocommit=True) as connection:
        yield connection


def provision(connection, project):
    token = os.environ.get(project.token_ref, '')
    if len(token) < 32 or token == os.environ.get('REGISTRY_ADMIN_TOKEN') or not os.environ.get(project.credential_ref):
        raise IntegrationUnavailable
    from psycopg.types.json import Jsonb
    connection.execute('INSERT INTO workflow.projects (project_id,principal_id,token_digest,config) VALUES (%s,%s,%s,%s)',
                       (project.project_id, project.principal_id, token_digest(token), Jsonb(project.model_dump())))


def authorized(connection, project_id, token):
    if not token or len(token) < 32:
        raise ScopeDenied
    row = connection.execute('SELECT config FROM workflow.projects WHERE project_id=%s AND token_digest=%s',
                             (project_id, token_digest(token))).fetchone()
    if not row:
        raise ScopeDenied
    project = Project.model_validate(row['config'])
    if token_digest(os.environ.get(project.token_ref, '')) != token_digest(token):
        raise ScopeDenied
    return project
