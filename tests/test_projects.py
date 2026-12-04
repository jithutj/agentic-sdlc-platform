"""Synthetic registry contracts; no external access."""
from uuid import uuid4
import pytest
from pydantic import ValidationError
from app.projects import Project
from app.linear import verify, ScopeDenied


def project(name='alpha'):
    return dict(project_id=name, owner_id='owner-'+name, principal_id='connector-'+name,
                token_ref='PROJECT_'+name.upper()+'_TOKEN', credential_ref='PROJECT_'+name.upper()+'_LINEAR',
                repositories=['synthetic/'+name], allowed_operations=['draft'],
                issues={'AAA-1': dict(workspace_id=str(uuid4()), team_id=str(uuid4()), team_key='AAA',
                                     issue_uuid=str(uuid4()), linear_project_id='none')},
                objective='Plan: Draft a scoped synthetic project. QA: Independent review required.')


@pytest.mark.parametrize('field,value', [('allowed_operations',['push']),('token_ref','PROJECT_OTHER_TOKEN'),
                                        ('owner_id',''),('approved',True),('repositories',['other'])])
def test_invalid_registry_contract(field,value):
    with pytest.raises(ValidationError):
        Project.model_validate(project() | {field:value})


@pytest.mark.parametrize('field', ['workspace_id','team_id','team_key','issue_uuid','linear_project_id'])
def test_generic_linear_checks_every_binding(monkeypatch,field):
    binding=project()['issues']['AAA-1']
    data={'data':{'organization':{'id':binding['workspace_id']}, 'issue':{
        'id':binding['issue_uuid'], 'identifier':'AAA-1',
        'team':{'id':binding['team_id'],'key':'AAA'}, 'project':None}}}
    monkeypatch.setattr('app.linear.post_json',lambda *args:data)
    verify('synthetic-key','AAA-1',binding)
    with pytest.raises(ScopeDenied):
        verify('synthetic-key','AAA-1',binding | {field:'wrong'})


def test_credential_reference_cannot_alias_longer_project_namespace():
    with pytest.raises(ValidationError):
        Project.model_validate(project('alpha') | {'credential_ref':'PROJECT_ALPHA_OTHER_LINEAR'})


def test_generic_windmill_connector_has_project_scoped_secret_and_fixed_url(monkeypatch):
    import sys,json
    from types import SimpleNamespace
    from windmill import issue_dispatch
    paths=[]; requests=[]
    def variable(path):
        paths.append(path)
        return 'synthetic-project-token-for-testing-only'
    class Response:
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def read(self,limit):
            return json.dumps(dict(run_id='r',thread_id='t',status='awaiting_human_review',
                                   codex_executed=False,git_write_performed=False)).encode()
    class Opener:
        def open(self,request,timeout):
            requests.append(request)
            return Response()
    monkeypatch.setitem(sys.modules,'wmill',SimpleNamespace(get_variable=variable))
    monkeypatch.setattr(issue_dispatch,'build_opener',lambda *a:Opener())
    result=issue_dispatch.main('alpha','AAA-1','synthetic/alpha')
    assert paths==['f/projects/alpha/intake_token']
    assert requests[0].full_url=='http://intake:8000/v2/intake'
    assert json.loads(requests[0].data)['operation']=='draft'
    assert 'synthetic-project-token' not in str(result)
