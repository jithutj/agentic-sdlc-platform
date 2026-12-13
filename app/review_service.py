"""Issue decisions into existing approvals, then use the existing resume gate."""
from uuid import uuid4

from .projects import Project
from .review_auth import ReviewDenied, audit
from .workflow_store import (PersistentWorkflows, ResumeDenied, WorkflowNotFound,
                             artifact_digest, public_state)


class ReviewConflict(Exception):
    """The displayed review is no longer actionable."""


def project_scope(connection, human, project_id, run_id=None, thread_id=None):
    row = connection.execute('''SELECT p.config FROM workflow.projects p
        JOIN workflow.reviewer_projects m ON m.project_id=p.project_id
        JOIN workflow.reviewers h ON h.reviewer_id=m.reviewer_id
        JOIN workflow.review_sessions s ON s.reviewer_id=h.reviewer_id
        WHERE p.project_id=%s AND h.reviewer_id=%s AND m.active AND h.active
          AND s.token_digest=%s AND s.expires_at>clock_timestamp()
          AND NOT EXISTS(SELECT 1 FROM workflow.review_session_revocations x WHERE x.token_digest=s.token_digest)''',
        (project_id, human['reviewer_id'], human['token_digest'])).fetchone()
    if not row:
        raise ReviewDenied
    project = Project.model_validate(row['config'])
    if human['subject'] in (project.principal_id, project.owner_id):
        raise ReviewDenied
    if run_id is not None:
        scope = connection.execute('''SELECT 1 FROM workflow.run_scopes
            WHERE project_id=%s AND principal_id=%s AND run_id=%s AND thread_id=%s AND operation='draft' ''',
            (project_id, project.principal_id, run_id, thread_id)).fetchone()
        if not scope:
            raise ReviewDenied
    return project


def projects(connection, human):
    rows = connection.execute('''SELECT project_id FROM workflow.reviewer_projects
        WHERE reviewer_id=%s AND active ORDER BY project_id''', (human['reviewer_id'],)).fetchall()
    result = []
    for row in rows:
        try:
            project_scope(connection, human, row['project_id'])
        except ReviewDenied:
            continue
        result.append(row['project_id'])
    return result


def runs(connection, human, project_id):
    project_scope(connection, human, project_id)
    rows = connection.execute('''SELECT s.run_id,s.thread_id FROM workflow.run_scopes s
        JOIN workflow.runs r USING(project_id,run_id,thread_id)
        WHERE s.project_id=%s ORDER BY r.created_at DESC LIMIT 50''', (project_id,)).fetchall()
    workflows = PersistentWorkflows(connection)
    return [{key: state[key] for key in ('project_id','run_id','thread_id','status')}
            for row in rows for state in [workflows.read(project_id,row['run_id'],row['thread_id'])]]


def open_view(connection, human, project_id, run_id, thread_id):
    project = project_scope(connection, human, project_id, run_id, thread_id)
    workflows = PersistentWorkflows(connection)
    with workflows._locked(thread_id):
        state = workflows.read(project_id, run_id, thread_id)
        result = {'state': state, 'scope': {'operation': 'draft', 'level': 'A1',
                  'repositories': project.repositories, 'principal_id': project.principal_id,
                  'codex_execution': False, 'github_writes': False, 'deployment': False}}
        try:
            pending = workflows.pending_review(project_id, run_id, thread_id)
        except ResumeDenied:
            return result | {'view': None}
        view_id = str(uuid4())
        row = connection.execute('''INSERT INTO workflow.review_views
            (view_id,reviewer_id,session_digest,project_id,principal_id,run_id,thread_id,operation,
             checkpoint_id,state_digest,artifact_digest,expires_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,'draft',%s,%s,%s,clock_timestamp()+interval '10 minutes')
            RETURNING view_id,checkpoint_id,state_digest,artifact_digest,expires_at''',
            (view_id,human['reviewer_id'],human['token_digest'],project_id,project.principal_id,run_id,thread_id,
             pending['checkpoint_id'],pending['state_digest'],artifact_digest(state))).fetchone()
        # pending_review hashes full state. Draft graph public state is the same
        # artifact projection; analyst fields are included by public_state.
        audit(connection, 'viewed', human['reviewer_id'], project_id, view_id=view_id,
              run_id=run_id,thread_id=thread_id,checkpoint_id=row['checkpoint_id'],
              state_digest=row['state_digest'],artifact_digest=row['artifact_digest'],operation='draft')
        return result | {'view': row}


def issue(connection, human, view_id, decision):
    """Internal issuer; caller must hold the thread lock. Never exposed as an API."""
    if decision not in ('approve','reject'):
        raise ReviewDenied
    view = connection.execute('''SELECT * FROM workflow.review_views WHERE view_id=%s
        AND reviewer_id=%s AND session_digest=%s AND expires_at>clock_timestamp()''',
        (view_id,human['reviewer_id'],human['token_digest'])).fetchone()
    if not view:
        raise ReviewConflict
    project_scope(connection,human,view['project_id'],view['run_id'],view['thread_id'])
    workflows = PersistentWorkflows(connection)
    try:
        pending = workflows.pending_review(view['project_id'],view['run_id'],view['thread_id'])
    except ResumeDenied:
        raise ReviewConflict from None
    if any(pending[key]!=view[key] for key in ('checkpoint_id','state_digest')):
        raise ReviewConflict
    state = workflows._snapshot(workflows._identity(view['project_id'],view['run_id'],view['thread_id'])).values
    if artifact_digest(state)!=view['artifact_digest']:
        raise ReviewConflict
    if connection.execute('SELECT 1 FROM workflow.approvals WHERE human_review_id=%s',(view_id,)).fetchone():
        raise ReviewConflict
    approval_id = str(uuid4())
    with connection.transaction():
        expires = connection.execute('''INSERT INTO workflow.approvals
            (approval_id,thread_id,checkpoint_id,state_digest,approver_id,expires_at,decision,human_review_id)
            VALUES (%s,%s,%s,%s,%s,LEAST(%s,clock_timestamp()+interval '5 minutes'),%s,%s)
            RETURNING expires_at''',
            (approval_id,view['thread_id'],view['checkpoint_id'],view['state_digest'],human['subject'],
             view['expires_at'],decision,view_id)).fetchone()['expires_at']
        connection.execute('''INSERT INTO workflow.scoped_approvals
            (approval_id,project_id,principal_id,run_id,operation,checkpoint_id,artifact_digest,approver_id,expires_at)
            VALUES (%s,%s,%s,%s,'draft',%s,%s,%s,%s)''',
            (approval_id,view['project_id'],view['principal_id'],view['run_id'],view['checkpoint_id'],
             view['artifact_digest'],human['subject'],expires))
        audit(connection,'issued',human['reviewer_id'],view['project_id'],approval_id,
              run_id=view['run_id'],thread_id=view['thread_id'],principal_id=view['principal_id'],
              checkpoint_id=view['checkpoint_id'],state_digest=view['state_digest'],
              artifact_digest=view['artifact_digest'],operation='draft',decision=decision,
              subject=human['subject'],expires_at=expires.isoformat())
    return approval_id, view


def decide(connection,human,view_id,decision):
    row=connection.execute('SELECT thread_id FROM workflow.review_views WHERE view_id=%s AND reviewer_id=%s',
                           (view_id,human['reviewer_id'])).fetchone()
    if not row:
        raise ReviewDenied
    workflows=PersistentWorkflows(connection)
    with workflows._locked(row['thread_id']):
        approval_id, view=issue(connection,human,view_id,decision)
        state=workflows.resume(view['project_id'],view['run_id'],view['thread_id'],approval_id)
        return {'approval_id':approval_id,'state':state,'codex_executed':False,'git_write_performed':False}


def revoke(connection,human,approval_id):
    row=connection.execute('''SELECT v.* FROM workflow.review_views v
        JOIN workflow.approvals a ON a.human_review_id=v.view_id
        WHERE a.approval_id=%s AND v.reviewer_id=%s''',(approval_id,human['reviewer_id'])).fetchone()
    if not row:
        raise ReviewDenied
    workflows=PersistentWorkflows(connection)
    with workflows._locked(row['thread_id']):
        project_scope(connection,human,row['project_id'],row['run_id'],row['thread_id'])
        if connection.execute('SELECT 1 FROM workflow.approval_uses WHERE approval_id=%s',(approval_id,)).fetchone():
            raise ReviewConflict
        with connection.transaction():
            result=connection.execute('''INSERT INTO workflow.approval_revocations(approval_id,reviewer_id)
                VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING approval_id''',
                (approval_id,human['reviewer_id'])).fetchone()
            if not result:
                raise ReviewConflict
            audit(connection,'revoked',human['reviewer_id'],row['project_id'],approval_id)
    return {'status':'revoked'}
