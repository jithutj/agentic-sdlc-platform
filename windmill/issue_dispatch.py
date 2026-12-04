#requirements:
#wmill==1.875.0
"""Reusable manual dispatcher. No credentials in job arguments or arbitrary URLs."""
import hashlib
import json
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main(project_id: str, issue_id: str, repository: str) -> dict:
    import re
    import wmill
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,63}', project_id):
        raise ValueError('Invalid project identifier')
    token = wmill.get_variable('f/projects/' + project_id + '/intake_token')
    payload = dict(project_id=project_id, issue_id=issue_id, repository=repository, operation='draft')
    key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    request = Request('http://intake:8000/v2/intake', data=json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token,
                               'Idempotency-Key': key}, method='POST')
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=20) as response:
            raw = response.read(65537)
        if len(raw)>65536:
            raise ValueError
        result = json.loads(raw)
        return {k: result[k] for k in ('run_id','thread_id','status','codex_executed','git_write_performed')}
    except Exception:
        raise RuntimeError('Project dispatch unavailable; inspect platform status without sharing secrets') from None
