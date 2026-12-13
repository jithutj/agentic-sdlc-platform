"""Human UI/API boundary and graph compatibility without a database."""
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from app.review_app import app, origin
from app.review_auth import password_hash, password_matches
from app.workflow import build_graph
from app.workflow_store import initial_state
from app.models import Task


def client():return TestClient(app,base_url='http://localhost:8002')


def test_password_hash_salted_and_fails_closed():
    value='synthetic-review-password'
    encoded=password_hash(value)
    assert value not in encoded
    assert password_hash(value)!=encoded
    assert password_matches(value,encoded)
    assert not password_matches('incorrect-password',encoded)
    for invalid in ('plain-text','scrypt-1-1-1$00$00',None):
        assert not password_matches(value,invalid)
    with pytest.raises(ValueError):password_hash('short')


@pytest.mark.parametrize('configured',['http://0.0.0.0:8002','https://localhost:8002','http://localhost:8002/path','http://evil.example:8002','http://user:password@localhost:8002'])
def test_origin_must_be_explicit_loopback(monkeypatch,configured):
    monkeypatch.setenv('REVIEW_ORIGIN',configured)
    with pytest.raises(ValueError):origin()


def test_ui_has_csp_no_store_and_escaped_rendering():
    c=client();response=c.get('/')
    assert response.status_code==200
    assert response.headers['cache-control']=='no-store'
    assert "frame-ancestors 'none'" in response.headers['content-security-policy']
    code=c.get('/review.js').text
    assert 'innerHTML' not in code and 'textContent' in code
    for path in ('/draft','/analysis','/v1/intake','/v2/projects','/docs','/openapi.json'):
        assert c.get(path).status_code==404


def test_anonymous_and_csrf_origin_body_boundaries():
    c=client()
    assert c.get('/api/session').status_code==401
    assert c.post('/api/decisions',json={'approved':True}).status_code==403
    assert c.post('/api/login',json={},headers={'Origin':'http://evil.example'}).status_code==403
    assert c.get('/',headers={'Host':'evil.example'}).status_code==400
    headers={'Origin':'http://localhost:8002'}
    assert c.post('/api/login',json={'username':'reviewer','password':'x'*5000},headers=headers).status_code==413
    assert c.post('/api/login',content='username=reviewer',headers=headers).status_code==415
    assert c.post('/api/decisions',json={'reviewer_id':'forged','approved':True},headers=headers).status_code==401


@pytest.mark.parametrize('decision,status',[('approve','human_reviewed'),('reject','human_rejected')])
def test_same_graph_version_resumes_approve_and_reject(decision,status):
    task=Task(project_id='alpha',run_id='example',objective='Synthetic artifact')
    config={'configurable':{'thread_id':str(uuid4())}}
    graph=build_graph(InMemorySaver());graph.invoke(initial_state(task,config['configurable']['thread_id']),config)
    command={'approval_id':str(uuid4())}
    if decision=='reject':command['decision']='reject'
    graph.invoke(Command(resume=command),config)
    assert graph.get_state(config).values['status']==status
    assert graph.get_state(config).next==()
