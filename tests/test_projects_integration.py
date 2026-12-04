"""Two independent projects through authenticated HTTP, real PostgreSQL/LangGraph.

Only Linear transport is mocked. Synthetic rows are retained, never deleted.
"""
import os
from uuid import uuid4
import psycopg
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.workflow_store import open_workflows
from app.database import connection_parameters
from test_projects import project

pytestmark=[pytest.mark.integration,pytest.mark.skipif(os.getenv('RUN_WORKFLOW_INTEGRATION')!='1',reason='Requires isolated PostgreSQL')]


def test_two_projects_registry_dispatch_and_isolation(monkeypatch):
    monkeypatch.setenv('WORKFLOW_PERSISTENCE','postgres')
    admin='synthetic-admin-'+uuid4().hex
    monkeypatch.setenv('REGISTRY_ADMIN_TOKEN',admin)
    client=TestClient(app)
    configs=[]; headers=[]; runs=[]
    for prefix in ('alpha','beta'):
        name=prefix+uuid4().hex[:8]
        config=project(name)
        token='synthetic-project-'+uuid4().hex
        monkeypatch.setenv(config['token_ref'],token)
        monkeypatch.setenv(config['credential_ref'],'synthetic-linear-key')
        h={'Authorization':'Bearer '+token,'Idempotency-Key':'same-event-key-001'}
        assert client.post('/v2/projects',json=config,headers=h).status_code==401
        assert client.post('/v2/projects',json=config,headers={'Authorization':'Bearer '+admin}).status_code==200
        configs.append(config); headers.append(h)
    def lookup(key,issue,binding):
        assert key=='synthetic-linear-key' and issue=='AAA-1'
        assert binding in [c['issues']['AAA-1'] for c in configs]
    monkeypatch.setattr('app.project_api.verify',lookup)
    for c,h in zip(configs,headers):
        payload=dict(project_id=c['project_id'],issue_id='AAA-1',repository=c['repositories'][0])
        result=client.post('/v2/intake',json=payload,headers=h)
        assert result.status_code==200,result.text
        run=result.json(); runs.append(run)
        assert run['status']=='awaiting_human_review'
        assert client.post('/v2/intake',json=payload,headers=h).json()==run
        assert client.post('/v2/intake',json=payload|{'principal_id':'owner'},headers=h).status_code==422
        assert client.post('/v2/intake',json=payload|{'operation':'push'},headers=h).status_code==422
        assert client.post('/v2/intake',json=payload|{'repository':'unauthorized/repo'},headers=h).status_code==403
        assert client.post('/v2/intake',json=payload|{'issue_id':'OTHER-1'},headers=h).status_code==403
    assert runs[0]['thread_id']!=runs[1]['thread_id']
    for index in (0,1):
        own,other=configs[index],configs[1-index]
        h=headers[index]; foreign=runs[1-index]; ownrun=runs[index]
        assert client.get('/v2/projects/'+other['project_id'],headers=h).status_code==403
        assert client.get('/v2/projects/unknown',headers=h).status_code==403
        assert client.post('/v2/intake',json=dict(project_id=other['project_id'],issue_id='AAA-1',repository=other['repositories'][0]),headers=h).status_code==403
        base='/v2/projects/'+own['project_id']+'/runs/'
        assert client.get(base+foreign['run_id']+'/'+foreign['thread_id'],headers=h).status_code==404
        assert client.get(base+ownrun['run_id']+'/'+ownrun['thread_id'],headers=h).json()['status']=='awaiting_human_review'
        assert client.get('/v2/projects/'+own['project_id'],headers=h).json()==own
    # Admin-only synthetic future approval; runtime cannot issue it.
    with open_workflows() as workflows:
        pending=workflows.pending_review(configs[0]['project_id'],runs[0]['run_id'],runs[0]['thread_id'])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            workflows.connection.execute("INSERT INTO workflow.scoped_approvals(approval_id) VALUES ('forbidden')")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            workflows.connection.execute('UPDATE workflow.projects SET config=config WHERE false')
    params=connection_parameters(read_only=False)
    params.update(user='postgres',password=os.environ['CHECKPOINT_TEST_ADMIN_PASSWORD'])
    approval=str(uuid4())
    with psycopg.connect(**params,autocommit=True) as conn:
        conn.execute('''INSERT INTO workflow.scoped_approvals
            (approval_id,project_id,principal_id,run_id,operation,checkpoint_id,artifact_digest,approver_id,expires_at)
            VALUES (%s,%s,%s,%s,'draft',%s,%s,'independent-human',now()+interval '1 hour')''',
            (approval,configs[0]['project_id'],configs[0]['principal_id'],runs[0]['run_id'],pending['checkpoint_id'],pending['state_digest']))
    with psycopg.connect(**params,autocommit=True) as conn:
        for principal, operation, approver in (
            (configs[1]['principal_id'], 'draft', 'independent-human'),
            (configs[0]['principal_id'], 'push', 'independent-human'),
            (configs[0]['principal_id'], 'draft', configs[0]['principal_id'])):
            with pytest.raises(psycopg.IntegrityError):
                conn.execute("""INSERT INTO workflow.scoped_approvals
                    (approval_id,project_id,principal_id,run_id,operation,checkpoint_id,artifact_digest,approver_id,expires_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,now()+interval '1 hour')""",
                    (str(uuid4()),configs[0]['project_id'],principal,runs[0]['run_id'],operation,
                     pending['checkpoint_id'],pending['state_digest'],approver))
    assert client.get('/v2/projects/'+configs[0]['project_id']+'/approvals/'+approval,headers=headers[0]).status_code==200
    assert client.get('/v2/projects/'+configs[1]['project_id']+'/approvals/'+approval,headers=headers[1]).status_code==404
    assert client.get('/v2/projects/'+configs[0]['project_id']+'/approvals/'+approval,headers=headers[1]).status_code==403
