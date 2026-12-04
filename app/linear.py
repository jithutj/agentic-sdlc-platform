"""Identity-only Linear reader. Provider text never authorizes operations."""
from .integration_http import post_json, IntegrationUnavailable, ScopeDenied

QUERY = '''query IssueIdentity($id: String!) {
 organization { id }
 issue(id: $id) { id identifier team { id key } project { id } }
}'''


def verify(key, issue_id, binding):
    if not key:
        raise IntegrationUnavailable
    data = post_json('https://api.linear.app/graphql',
                     {'query': QUERY, 'variables': {'id': issue_id}}, {'Authorization': key})
    try:
        issue = data['data']['issue']
        actual = dict(workspace_id=data['data']['organization']['id'], team_id=issue['team']['id'],
                      team_key=issue['team']['key'], issue_uuid=issue['id'],
                      linear_project_id=issue['project']['id'] if issue['project'] else 'none')
        if data.get('errors') or issue['identifier'] != issue_id or actual != binding:
            raise ScopeDenied
    except (KeyError, TypeError):
        raise ScopeDenied from None
