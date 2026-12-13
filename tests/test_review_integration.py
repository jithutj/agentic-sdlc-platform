"""Synthetic human/project identities, real PostgreSQL, HTTP API and LangGraph."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
import subprocess
import sys
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
import pytest
from fastapi.testclient import TestClient
from app.main import app as intake_app
from app.review_app import app, COOKIE
from app.review_auth import provision, authenticate
from app.review_service import issue, revoke
from app import review_service
from app.workflow_store import PersistentWorkflows, ResumeDenied, open_workflows, workflow_parameters
from test_projects import project

pytestmark=[pytest.mark.integration,pytest.mark.skipif(os.getenv('RUN_WORKFLOW_INTEGRATION')!='1',reason='Requires isolated PostgreSQL')]
PASSWORD='synthetic-human-password-only'
ORIGIN='http://localhost:8002'


@contextmanager
def admin():
    params=workflow_parameters() | {'user':'postgres','password':os.environ['CHECKPOINT_TEST_ADMIN_PASSWORD']}
    with psycopg.connect(**params,autocommit=True,row_factory=dict_row) as conn:yield conn


@contextmanager
def reviewer():
    params=workflow_parameters() | {'user':'sdlc_review','password':os.environ['REVIEW_DB_PASSWORD']}
    with psycopg.connect(**params,autocommit=True,row_factory=dict_row) as conn:yield conn


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr('app.review_app.connect',reviewer)
    monkeypatch.setenv('REVIEW_ORIGIN',ORIGIN)
    monkeypatch.setenv('WORKFLOW_PERSISTENCE','postgres')
    monkeypatch.setattr('app.project_api.verify',lambda *args:None)
    monkeypatch.setenv('REGISTRY_ADMIN_TOKEN','synthetic-registry-admin-'+uuid4().hex)
    c=TestClient(intake_app);configs=[];states=[]
    for prefix in ('alpha','beta'):
        config=project(prefix+uuid4().hex[:8]);configs.append(config)
        config['issues']['AAA-2']=dict(config['issues']['AAA-1'],issue_uuid=str(uuid4()))
        token='synthetic-service-'+uuid4().hex
        monkeypatch.setenv(config['token_ref'],token);monkeypatch.setenv(config['credential_ref'],'synthetic-linear')
        assert c.post('/v2/projects',json=config,headers={'Authorization':'Bearer '+os.environ['REGISTRY_ADMIN_TOKEN']}).status_code==200
        project_states=[]
        for issue_id in ('AAA-1','AAA-2'):
            result=c.post('/v2/intake',json={'project_id':config['project_id'],'issue_id':issue_id,'repository':config['repositories'][0]},
                          headers={'Authorization':'Bearer '+token,'Idempotency-Key':'synthetic-'+issue_id})
            assert result.status_code==200;project_states.append(result.json())
        states.append(project_states)
    username='reviewer'+uuid4().hex[:10];subject='human:'+uuid4().hex
    with admin() as conn:
        # Test-only time shift of the synthetic login limiter, never a live DB.
        conn.execute("UPDATE workflow.review_login_limits SET window_start=clock_timestamp()-interval '16 minutes'")
        human_id=provision(conn,username,subject,[configs[0]['project_id']],PASSWORD)
    client=TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN})
    response=client.post('/api/login',json={'username':username,'password':PASSWORD})
    assert response.status_code==200
    client.headers['X-CSRF-Token']=response.json()['csrf']
    return {'client':client,'configs':configs,'states':states,'human_id':human_id,'username':username,'subject':subject}


def view(setup,index=0,run=0):
    state=setup['states'][index][run]
    return setup['client'].post('/api/views',json={key:state[key] for key in ('project_id','run_id','thread_id')})


def identity(setup,index=0,run=0):
    state=setup['states'][index][run]
    return tuple(state[key] for key in ('project_id','run_id','thread_id'))


def issued(setup):
    result=view(setup).json()
    with reviewer() as conn:
        human=authenticate(conn,setup['client'].cookies[COOKIE])
        with PersistentWorkflows(conn)._locked(identity(setup)[2]):
            approval_id,_=issue(conn,human,result['view']['view_id'],'approve')
    return approval_id


@pytest.mark.parametrize('decision,status',[('approve','human_reviewed'),('reject','human_rejected')])
def test_exact_artifact_decision_audit_and_replay(setup,decision,status):
    c=setup['client'];shown=view(setup).json()
    assert shown['state']['status']=='awaiting_human_review'
    assert shown['scope']['operation']=='draft' and shown['scope']['codex_execution'] is False
    assert shown['view']['artifact_digest'] and shown['view']['checkpoint_id']
    result=c.post('/api/decisions',json={'view_id':shown['view']['view_id'],'decision':decision})
    assert result.status_code==200,result.text
    body=result.json();assert body['state']['status']==status
    assert not body['codex_executed'] and not body['git_write_performed']
    with open_workflows() as workflows:assert workflows.read(*identity(setup))['status']==status
    assert c.post('/api/decisions',json={'view_id':shown['view']['view_id'],'decision':decision}).status_code==409
    assert view(setup).json()['view'] is None
    with admin() as conn:
        evidence=conn.execute('''SELECT a.*,s.project_id,s.run_id,s.operation,s.artifact_digest,v.reviewer_id
            FROM workflow.approvals a JOIN workflow.scoped_approvals s USING(approval_id)
            JOIN workflow.review_views v ON v.view_id=a.human_review_id WHERE a.approval_id=%s''',(body['approval_id'],)).fetchone()
        assert evidence['project_id']==identity(setup)[0] and evidence['thread_id']==identity(setup)[2]
        assert evidence['checkpoint_id']==shown['view']['checkpoint_id']
        assert evidence['state_digest']==shown['view']['state_digest']
        assert evidence['artifact_digest']==shown['view']['artifact_digest']
        assert evidence['approver_id']==setup['subject'] and evidence['reviewer_id']==setup['human_id']
        assert evidence['operation']=='draft' and evidence['decision']==decision
        events=conn.execute('SELECT event FROM workflow.review_audit WHERE approval_id=%s ORDER BY audit_id',(body['approval_id'],)).fetchall()
        assert [e['event'] for e in events]==['issued','reserved','completed']


def test_two_projects_cannot_cross_views_runs_decisions_or_audit(setup):
    c=setup['client'];alpha,beta=setup['configs']
    assert c.get('/api/session').json()['projects']==[alpha['project_id']]
    assert len(c.get('/api/runs',params={'project_id':alpha['project_id']}).json())==2
    assert c.get('/api/runs',params={'project_id':beta['project_id']}).status_code==403
    assert view(setup,index=1).status_code==403
    with reviewer() as conn:
        human=authenticate(conn,c.cookies[COOKIE])
        with pytest.raises(Exception):review_service.project_scope(conn,human,'unknown')
    # An independently authenticated second reviewer belongs only to beta.
    name='second'+uuid4().hex[:8]
    with admin() as conn:provision(conn,name,'human:'+uuid4().hex,[beta['project_id']],PASSWORD)
    second=TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN})
    login=second.post('/api/login',json={'username':name,'password':PASSWORD});second.headers['X-CSRF-Token']=login.json()['csrf']
    state=setup['states'][1][0]
    shown=second.post('/api/views',json={k:state[k] for k in ('project_id','run_id','thread_id')}).json()
    assert c.post('/api/decisions',json={'view_id':shown['view']['view_id'],'decision':'approve'}).status_code==403
    assert second.get('/api/runs',params={'project_id':alpha['project_id']}).status_code==403
    assert second.post('/api/decisions',json={'view_id':shown['view']['view_id'],'decision':'reject'}).json()['state']['status']=='human_rejected'
    assert c.get('/api/audit').status_code==404


@pytest.mark.parametrize('subject_field',['principal_id','owner_id'])
def test_self_approval_rejected_even_with_membership(setup,subject_field):
    with admin() as conn:
        conn.execute('UPDATE workflow.reviewers SET subject=%s WHERE reviewer_id=%s',
                     (setup['configs'][0][subject_field],setup['human_id']))
    assert view(setup).status_code==403
    assert setup['client'].get('/api/session').json()['projects']==[]


def test_forged_reviewer_scope_and_service_tokens_fail(setup):
    c=setup['client'];shown=view(setup).json();payload={'view_id':shown['view']['view_id'],'decision':'approve'}
    for extra in ({'reviewer_id':'admin'},{'operation':'deploy'},{'expires_at':'forever'},{'approval_id':str(uuid4())}):
        assert c.post('/api/decisions',json=payload|extra).status_code==422
    assert c.post('/api/decisions',json=payload,headers={'X-CSRF-Token':'wrong'}).status_code==403
    assert c.post('/api/decisions',json=payload,headers={'Origin':'http://evil.example'}).status_code==403
    service=TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN,'Authorization':'Bearer synthetic-service-token'})
    assert service.get('/api/session').status_code==401
    assert service.post('/api/decisions',json=payload).status_code==401
    cookie=str(c.cookies)
    assert 'httponly' in c.post('/api/login',json={'username':setup['username'],'password':PASSWORD}).headers['set-cookie'].lower()


@pytest.mark.parametrize('invalid',['view_expired','stale','artifact','membership','disabled','session_expired','logout'])
def test_stale_expired_revoked_authentication_fails_closed(setup,invalid):
    c=setup['client'];shown=view(setup).json();view_id=shown['view']['view_id']
    if invalid=='stale':
        with open_workflows() as workflows:
            workflows.graph.update_state({'configurable':{'thread_id':identity(setup)[2]}},{'draft':'Changed synthetic artifact'})
    elif invalid=='logout':assert c.post('/api/logout',json={}).status_code==200
    else:
        with admin() as conn:
            if invalid=='view_expired':conn.execute("UPDATE workflow.review_views SET expires_at=clock_timestamp()-interval '1 second' WHERE view_id=%s",(view_id,))
            elif invalid=='artifact':conn.execute("UPDATE workflow.review_views SET artifact_digest=%s WHERE view_id=%s",('0'*64,view_id))
            elif invalid=='membership':conn.execute('UPDATE workflow.reviewer_projects SET active=false WHERE reviewer_id=%s',(setup['human_id'],))
            elif invalid=='disabled':conn.execute('UPDATE workflow.reviewers SET active=false WHERE reviewer_id=%s',(setup['human_id'],))
            elif invalid=='session_expired':conn.execute("UPDATE workflow.review_sessions SET expires_at=clock_timestamp()-interval '1 second' WHERE reviewer_id=%s",(setup['human_id'],))
    result=c.post('/api/decisions',json={'view_id':view_id,'decision':'approve'})
    assert result.status_code in (401,403,409),result.text
    with open_workflows() as workflows:assert workflows.read(*identity(setup))['status']=='awaiting_human_review'


@pytest.mark.parametrize('invalid',['expired','revoked','checkpoint','artifact','reviewer','cross_project','membership','session'])
def test_internal_gate_rechecks_human_bindings(setup,invalid):
    approval=issued(setup)
    if invalid=='revoked':
        response=setup['client'].post('/api/revocations',json={'approval_id':approval})
        assert response.status_code==200
    else:
        with admin() as conn:
            if invalid=='expired':conn.execute("UPDATE workflow.approvals SET created_at=clock_timestamp()-interval '2 hours',expires_at=clock_timestamp()-interval '1 hour' WHERE approval_id=%s",(approval,))
            elif invalid=='checkpoint':conn.execute("UPDATE workflow.approvals SET checkpoint_id='stale' WHERE approval_id=%s",(approval,))
            elif invalid=='artifact':conn.execute('UPDATE workflow.scoped_approvals SET artifact_digest=%s WHERE approval_id=%s',('0'*64,approval))
            elif invalid=='reviewer':conn.execute("UPDATE workflow.approvals SET approver_id='forged-reviewer' WHERE approval_id=%s",(approval,))
            elif invalid=='cross_project':conn.execute('UPDATE workflow.approvals SET thread_id=%s WHERE approval_id=%s',(identity(setup,1)[2],approval))
            elif invalid=='membership':conn.execute('UPDATE workflow.reviewer_projects SET active=false WHERE reviewer_id=%s',(setup['human_id'],))
            elif invalid=='session':conn.execute('INSERT INTO workflow.review_session_revocations SELECT token_digest FROM workflow.review_sessions WHERE reviewer_id=%s',(setup['human_id'],))
    with reviewer() as conn:
        with pytest.raises(ResumeDenied):PersistentWorkflows(conn).resume(*identity(setup),approval)
    with open_workflows() as workflows:assert workflows.read(*identity(setup))['status']=='awaiting_human_review'


def test_concurrent_decisions_only_one_consumption(setup):
    c=setup['client'];view_id=view(setup).json()['view']['view_id']
    def decide(_):
        client=TestClient(app,base_url=ORIGIN,headers=dict(c.headers));client.cookies.update(c.cookies)
        return client.post('/api/decisions',json={'view_id':view_id,'decision':'approve'}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:assert sorted(pool.map(decide,range(2)))==[200,409]


def test_crash_after_reservation_requires_new_human_review(setup,monkeypatch):
    view_id=view(setup).json()['view']['view_id'];original=PersistentWorkflows.resume
    def broken(self,*args):
        def crash(*a,**kw):raise RuntimeError('synthetic crash')
        self.graph.invoke=crash
        return original(self,*args)
    with monkeypatch.context() as patch:
        patch.setattr(PersistentWorkflows,'resume',broken)
        assert setup['client'].post('/api/decisions',json={'view_id':view_id,'decision':'approve'}).status_code==503
    with admin() as conn:
        approval=conn.execute('SELECT approval_id FROM workflow.approvals WHERE human_review_id=%s',(view_id,)).fetchone()['approval_id']
        assert conn.execute('SELECT 1 FROM workflow.approval_uses WHERE approval_id=%s',(approval,)).fetchone()
    with reviewer() as conn:
        with pytest.raises(ResumeDenied):PersistentWorkflows(conn).resume(*identity(setup),approval)
    assert setup['client'].post('/api/decisions',json={'view_id':view_id,'decision':'approve'}).status_code==409
    fresh=view(setup).json()['view']['view_id']
    assert setup['client'].post('/api/decisions',json={'view_id':fresh,'decision':'reject'}).json()['state']['status']=='human_rejected'


def test_session_and_pending_view_survive_fresh_process(setup):
    shown=view(setup).json()
    env=dict(os.environ,DB_USER='sdlc_review',DB_PASSWORD=os.environ['REVIEW_DB_PASSWORD'],
             TEST_SESSION=setup['client'].cookies[COOKIE],TEST_VIEW=shown['view']['view_id'])
    code="""
import os
from app.review_app import connect
from app.review_auth import authenticate
from app.review_service import decide
with connect() as connection:
    human=authenticate(connection,os.environ['TEST_SESSION'])
    result=decide(connection,human,os.environ['TEST_VIEW'],'approve')
    assert result['state']['status']=='human_reviewed'
print('Fresh process persisted human session/view/resume: passed')
"""
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True,timeout=30)
    assert result.returncode==0,'Fresh process review failed; driver details withheld'
    assert 'passed' in result.stdout


def test_review_role_and_agent_role_privilege_separation(setup):
    approval=issued(setup)
    with open_workflows() as workflows:
        with pytest.raises(ResumeDenied):workflows.resume(*identity(setup),approval)
        for sql in ('SELECT password_hash FROM workflow.reviewers','SELECT csrf FROM workflow.review_sessions',
                    "INSERT INTO workflow.approvals(approval_id) VALUES ('forbidden')"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):workflows.connection.execute(sql)
    with reviewer() as conn:
        for sql in ('UPDATE workflow.review_audit SET event=event WHERE false',
                    'DELETE FROM workflow.review_audit WHERE false',
                    'UPDATE workflow.approvals SET approver_id=approver_id WHERE false',
                    'UPDATE workflow.scoped_approvals SET artifact_digest=artifact_digest WHERE false',
                    'UPDATE workflow.review_views SET expires_at=expires_at WHERE false',
                    'UPDATE workflow.reviewers SET active=true WHERE false',
                    "INSERT INTO workflow.projects(project_id) VALUES ('forbidden')",'SELECT * FROM workflow.checkpoint_migrations'):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):conn.execute(sql)
    params=workflow_parameters()|{'dbname':'windmill','user':'sdlc_review','password':os.environ['REVIEW_DB_PASSWORD']}
    with pytest.raises(psycopg.OperationalError):psycopg.connect(**params)


def test_login_limiter_is_persistent_and_errors_redacted(setup):
    client=TestClient(app,base_url=ORIGIN,headers={'Origin':ORIGIN})
    for index in range(7):
        response=client.post('/api/login',json={'username':setup['username'],'password':'wrong-but-long-password'})
        assert response.status_code==401
        assert response.json()=={'detail':'Invalid sign-in'}
    assert client.post('/api/login',json={'username':setup['username'],'password':PASSWORD}).status_code==429
