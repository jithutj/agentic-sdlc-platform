"""Real local HTTP/restart proof using synthetic project/human fixtures only."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.cookiejar
import json
import secrets
from urllib.request import Request, build_opener, HTTPCookieProcessor, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError
from uuid import uuid4


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def verify(run, port):
    suffix=uuid4().hex[:8]
    configs=[];humans=[];tokens=[]
    for name in ('alpha','beta'):
        project=name+suffix
        namespace='PROJECT_'+project.upper()
        configs.append(dict(project_id=project,owner_id='owner-'+project,principal_id='connector-'+project,
            token_ref=namespace+'_TOKEN',credential_ref=namespace+'_LINEAR',repositories=['synthetic/'+project],
            allowed_operations=['draft'],objective='Plan a synthetic local artifact. QA: Independent human review only.',
            issues={issue:dict(workspace_id='00000000-0000-0000-0000-000000000001',
                    team_id='00000000-0000-0000-0000-000000000002',team_key='AAA',issue_uuid=str(uuid4()),
                    linear_project_id='none') for issue in ('AAA-1','AAA-2')}))
        humans.append(dict(username='reviewer'+project,subject='human:'+uuid4().hex,
                           projects=[project],password=secrets.token_urlsafe(24)))
        tokens.append(secrets.token_urlsafe(32))
    fixture=dict(configs=configs,humans=humans,tokens=tokens)
    setup_code='''
import json,os,sys
import psycopg
from psycopg.rows import dict_row
from app.projects import Project,registry_writer,provision as project
from app.review_auth import provision
from app.workflow_store import workflow_parameters
fixture=json.load(sys.stdin)
for config,token in zip(fixture['configs'],fixture['tokens']):
    os.environ[config['token_ref']]=token
    os.environ[config['credential_ref']]='synthetic-provider-not-used'
    with registry_writer() as connection:project(connection,Project.model_validate(config))
with psycopg.connect(**workflow_parameters(),autocommit=True,row_factory=dict_row) as connection:
    for human in fixture['humans']:provision(connection,**human)
print('Synthetic reviewer and registry fixtures provisioned')
'''
    run('run','--rm','--no-deps','migrate','python','-c',setup_code,input=json.dumps(fixture))
    create_code='''
import json,sys
from app.workflow_store import open_workflows
result=[]
for config in json.load(sys.stdin):
    states=[]
    with open_workflows() as workflows:
        for issue in config['issues']:
            payload=dict(project_id=config['project_id'],issue_id=issue,repository=config['repositories'][0],operation='draft',objective=config['objective'])
            state=workflows.intake(payload,'review-proof-'+issue,{'registry':config},planning={'objective':config['objective'],'execution_plan':['Synthetic planning only.'],'qa_plan':['Independent review.']})
            workflows.connection.execute("INSERT INTO workflow.run_scopes VALUES (%s,%s,%s,%s,'draft')",(config['project_id'],config['principal_id'],state['run_id'],state['thread_id']))
            states.append({key:state[key] for key in ('project_id','run_id','thread_id')})
    result.append(states)
print(json.dumps(result))
'''
    states=json.loads(run('exec','-T','api','python','-c',create_code,input=json.dumps(configs)))
    base=f'http://localhost:{port}'

    class Browser:
        def __init__(self):
            self.cookies=http.cookiejar.CookieJar();self.csrf=''
            self.opener=build_opener(ProxyHandler({}),NoRedirect(),HTTPCookieProcessor(self.cookies))
        def call(self,path,body=None,expected=200):
            headers={'Origin':base,'Content-Type':'application/json','X-CSRF-Token':self.csrf}
            req=Request(base+path,headers=headers,data=None if body is None else json.dumps(body).encode())
            try:
                with self.opener.open(req,timeout=30) as response:
                    status=response.status;raw=response.read();content_type=response.headers.get('Content-Type','')
            except HTTPError as error:
                status=error.code;raw=error.read();content_type=error.headers.get('Content-Type','')
            if status!=expected:raise RuntimeError('Human review HTTP proof failed: '+path+' status '+str(status))
            return json.loads(raw) if 'application/json' in content_type else raw.decode()
        def login(self,human):self.csrf=self.call('/api/login',{'username':human['username'],'password':human['password']})['csrf']

    a,b=Browser(),Browser();a.login(humans[0]);b.login(humans[1])
    assert 'Human review' in a.call('/')
    shown=a.call('/api/views',states[0][0]);view_id=shown['view']['view_id']
    assert shown['state']['status']=='awaiting_human_review'
    a.call('/api/views',states[1][0],expected=403)
    b.call('/api/views',states[0][0],expected=403)
    foreign=b.call('/api/views',states[1][0])
    a.call('/api/decisions',{'view_id':foreign['view']['view_id'],'decision':'approve'},expected=403)
    a.call('/api/decisions',{'view_id':view_id,'decision':'approve','reviewer_id':'forged'},expected=422)
    print('Human auth, exact artifact display and two-project HTTP isolation passed',flush=True)
    run('up','-d','--force-recreate','--no-deps','--wait','db')
    run('up','-d','--force-recreate','--no-deps','--wait','review','api','intake')
    assert a.call('/api/session')['username']==humans[0]['username']
    approved=a.call('/api/decisions',{'view_id':view_id,'decision':'approve'})
    assert approved['state']['status']=='human_reviewed'
    assert not approved['codex_executed'] and not approved['git_write_performed']
    a.call('/api/decisions',{'view_id':view_id,'decision':'approve'},expected=409)
    reject_view=a.call('/api/views',states[0][1])['view']['view_id']
    # Independent cookie jars send the SAME authenticated request concurrently.
    def reject(_):
        browser=Browser();browser.csrf=a.csrf
        for cookie in a.cookies:browser.cookies.set_cookie(cookie)
        headers={'Origin':base,'Content-Type':'application/json','X-CSRF-Token':browser.csrf}
        request=Request(base+'/api/decisions',headers=headers,data=json.dumps({'view_id':reject_view,'decision':'reject'}).encode())
        try:
            with browser.opener.open(request,timeout=30) as response:return response.status,json.load(response)
        except HTTPError as error:return error.code,None
    with ThreadPoolExecutor(max_workers=2) as pool:rejected=list(pool.map(reject,range(2)))
    assert sorted(code for code,_ in rejected)==[200,409]
    assert next(body for code,body in rejected if code==200)['state']['status']=='human_rejected'
    assert b.call('/api/decisions',{'view_id':foreign['view']['view_id'],'decision':'approve'})['state']['status']=='human_reviewed'
    run('up','-d','--force-recreate','--no-deps','--wait','review')
    assert a.call('/api/views',states[0][0])['state']['status']=='human_reviewed'
    assert a.call('/api/views',states[0][1])['state']['status']=='human_rejected'
    a.call('/api/logout',{});a.call('/api/session',expected=401)
    print(json.dumps({'human_review':'passed','fixtures':'synthetic','http':'real','postgres':'real',
                      'langgraph':'real','restart_session_and_view':True,'approve_and_reject':True,
                      'concurrent_replay_denied':True,'cross_project_denied':True,
                      'checkpoint_id':shown['view']['checkpoint_id'],'artifact_digest':shown['view']['artifact_digest']}),flush=True)
