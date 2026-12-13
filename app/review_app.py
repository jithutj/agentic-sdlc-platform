"""Localhost-only human control plane. No intake, demo or agent routes mounted."""
from contextlib import contextmanager
from pathlib import Path
import hmac
import os
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import Field
from typing import Literal

from .projects import Strict
from .review_auth import (LoginLimited, ReviewDenied, audit, authenticate, login,
                          token_digest)
from .review_service import ReviewConflict
from . import review_service as reviews
from .workflow_store import (ResumeDenied, WorkflowNotFound, WorkflowStateError,
                             workflow_parameters)

app = FastAPI(title='Local human review', docs_url=None, redoc_url=None, openapi_url=None)
COOKIE = 'sdlc_review_session'
STATIC = Path(__file__).with_name('review_static')


def origin():
    value = os.environ.get('REVIEW_ORIGIN', 'http://localhost:8002')
    parsed = urlsplit(value)
    if (parsed.scheme != 'http' or parsed.hostname not in ('localhost','127.0.0.1')
            or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment
            or not parsed.port):
        raise ValueError('Configure one explicit loopback HTTP origin with a port')
    return value


@contextmanager
def connect():
    if os.environ.get('WORKFLOW_PERSISTENCE') != 'postgres' or os.environ.get('DB_USER') != 'sdlc_review':
        raise ValueError('Separate review credentials required')
    with psycopg.connect(**workflow_parameters(), autocommit=True, row_factory=dict_row,
                         prepare_threshold=0) as connection:
        yield connection


@app.middleware('http')
async def boundary(request, call_next):
    headers = {'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
               'Referrer-Policy':'no-referrer',
               'Content-Security-Policy':"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}
    try:
        expected = origin()
        if request.url.path != '/health' and request.headers.get('host') != urlsplit(expected).netloc:
            response = JSONResponse({'detail':'Invalid host'},status_code=400)
        elif request.method not in ('GET','HEAD') and request.headers.get('origin') != expected:
            response = JSONResponse({'detail':'Invalid origin'},status_code=403)
        else:
            too_large = False
            body = bytearray()
            async for chunk in request.stream():
                if len(body)+len(chunk)>4096:
                    too_large=True;break
                body.extend(chunk)
            request._body=bytes(body)
            if too_large:
                response=JSONResponse({'detail':'Request too large'},status_code=413)
            elif request.method=='POST' and request.headers.get('content-type','').split(';')[0]!='application/json':
                response=JSONResponse({'detail':'JSON required'},status_code=415)
            else:
                response=await call_next(request)
    except Exception:
        # No raw DB, password, prompt or driver errors in responses or server logs.
        response=JSONResponse({'detail':'Review service unavailable'},status_code=503)
    response.headers.update(headers)
    return response


@app.exception_handler(RequestValidationError)
def invalid(request, error):
    return JSONResponse({'detail':'Invalid review request'},status_code=422)


@app.exception_handler(ReviewDenied)
def denied(request, error):
    return JSONResponse({'detail':'Project review denied'},status_code=403)


@app.exception_handler(ReviewConflict)
@app.exception_handler(ResumeDenied)
def conflict(request, error):
    return JSONResponse({'detail':'Review expired, consumed or stale; reopen the run'},status_code=409)


@app.exception_handler(WorkflowNotFound)
def missing(request, error):
    return JSONResponse({'detail':'Run not found'},status_code=404)


def session(request: Request):
    if not request.cookies.get(COOKIE):
        raise HTTPException(401,'Sign in required')
    with connect() as connection:
        try:
            human=authenticate(connection,request.cookies.get(COOKIE))
        except ReviewDenied:
            raise HTTPException(401,'Sign in required') from None
        if request.method not in ('GET','HEAD') and not hmac.compare_digest(
                human['csrf'],request.headers.get('x-csrf-token','')):
            raise HTTPException(403,'CSRF check failed')
    return human


class Login(Strict):
    username: str = Field(pattern=r'^[a-z][a-z0-9_.-]{2,63}$')
    password: str = Field(min_length=1,max_length=1024,repr=False)


class Run(Strict):
    project_id: str = Field(min_length=1,max_length=64)
    run_id: str = Field(min_length=1,max_length=128)
    thread_id: str = Field(pattern=r'^[a-f0-9-]{36}$')


class Decision(Strict):
    view_id: str = Field(pattern=r'^[a-f0-9-]{36}$')
    decision: Literal['approve','reject']


class Revocation(Strict):
    approval_id: str = Field(pattern=r'^[a-f0-9-]{36}$')


@app.get('/health')
def health():
    try:
        with connect() as connection:
            connection.execute('SELECT 1 FROM workflow.reviewers LIMIT 1')
        return {'status':'ok','external_writes':False}
    except (ValueError,psycopg.Error):
        return JSONResponse({'status':'unavailable'},status_code=503)


@app.get('/')
def index():return FileResponse(STATIC/'index.html',media_type='text/html')


@app.get('/review.js')
def javascript():return FileResponse(STATIC/'review.js',media_type='application/javascript')


@app.get('/review.css')
def styles():return FileResponse(STATIC/'review.css',media_type='text/css')


@app.post('/api/login')
def sign_in(data: Login,response: Response):
    with connect() as connection:
        try:token,csrf=login(connection,data.username,data.password)
        except LoginLimited:raise HTTPException(429,'Login temporarily limited') from None
        except ReviewDenied:raise HTTPException(401,'Invalid sign-in') from None
    response.set_cookie(COOKIE,token,max_age=1800,httponly=True,samesite='strict',path='/')
    return {'csrf':csrf}


@app.get('/api/session')
def me(human=Depends(session)):
    with connect() as connection:
        return {'username':human['username'],'csrf':human['csrf'],'projects':reviews.projects(connection,human)}


@app.post('/api/logout')
def logout(response: Response,human=Depends(session)):
    with connect() as connection:
        connection.execute('''INSERT INTO workflow.review_session_revocations(token_digest)
            VALUES (%s) ON CONFLICT DO NOTHING''',(human['token_digest'],))
        audit(connection,'logout',human['reviewer_id'])
    response.delete_cookie(COOKIE,path='/')
    return {'status':'signed_out'}


@app.get('/api/runs')
def pending(project_id: str,human=Depends(session)):
    if len(project_id)>64:raise HTTPException(422,'Invalid project')
    with connect() as connection:return reviews.runs(connection,human,project_id)


@app.post('/api/views')
def view(data: Run,human=Depends(session)):
    with connect() as connection:
        return reviews.open_view(connection,human,**data.model_dump())


@app.post('/api/decisions')
def decide(data: Decision,human=Depends(session)):
    with connect() as connection:
        return reviews.decide(connection,human,data.view_id,data.decision)


@app.post('/api/revocations')
def revoke(data: Revocation,human=Depends(session)):
    with connect() as connection:return reviews.revoke(connection,human,data.approval_id)
