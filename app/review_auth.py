"""Local human passwords and persistent opaque sessions, independent of connectors."""
import hashlib
import hmac
import secrets
from threading import BoundedSemaphore
from uuid import uuid4

from psycopg.types.json import Jsonb

HASH_SLOTS = BoundedSemaphore(2)


class ReviewDenied(Exception):
    """No human or project authority; never echo request content."""


class LoginLimited(Exception):
    """Persistent login attempt limit reached."""


def password_hash(password, salt=None):
    if not isinstance(password, str) or not 16 <= len(password.encode()) <= 1024:
        raise ValueError('Use a password of 16 to 1024 UTF-8 bytes')
    salt = salt or secrets.token_hex(16)
    with HASH_SLOTS:
        value = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768,
                               r=8, p=3, maxmem=64*1024*1024).hex()
    return 'scrypt-32768-8-3$' + salt + '$' + value


DUMMY = password_hash('not-a-real-human-password', '00'*16)


def password_matches(password, encoded):
    try:
        algorithm, salt, value = encoded.split('$')
        if algorithm != 'scrypt-32768-8-3' or len(salt) != 32 or len(value) != 128:
            return False
        return hmac.compare_digest(password_hash(password, salt), encoded)
    except (ValueError, TypeError, AttributeError):
        return False


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def audit(connection, event, reviewer_id, project_id=None, approval_id=None, **evidence):
    connection.execute('''INSERT INTO workflow.review_audit
        (event,reviewer_id,project_id,approval_id,evidence) VALUES (%s,%s,%s,%s,%s)''',
        (event, reviewer_id, project_id, approval_id, Jsonb(evidence)))


def login(connection, username, password):
    # Commit failed-attempt counters even when login fails. Limits span workers
    # and restarts; successful guesses do not reset the fixed-window allowance.
    for bucket, maximum in (('global', 40), ('user:'+username, 8)):
        row = connection.execute('''INSERT INTO workflow.review_login_limits VALUES (%s,1,clock_timestamp())
            ON CONFLICT(bucket) DO UPDATE SET
              attempts=CASE WHEN review_login_limits.window_start<clock_timestamp()-interval '15 minutes'
                            THEN 1 ELSE review_login_limits.attempts+1 END,
              window_start=CASE WHEN review_login_limits.window_start<clock_timestamp()-interval '15 minutes'
                            THEN clock_timestamp() ELSE review_login_limits.window_start END
            RETURNING attempts''', (bucket,)).fetchone()
        if row['attempts'] > maximum:
            raise LoginLimited
    human = connection.execute('SELECT * FROM workflow.reviewers WHERE username=%s', (username,)).fetchone()
    matched = password_matches(password, human['password_hash'] if human else DUMMY)
    if not human or not human['active'] or not matched:
        audit(connection, 'login_denied', 'anonymous')
        raise ReviewDenied
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    connection.execute('''INSERT INTO workflow.review_sessions(token_digest,reviewer_id,csrf,expires_at)
        VALUES (%s,%s,%s,clock_timestamp()+interval '30 minutes')''',
        (token_digest(token), human['reviewer_id'], csrf))
    audit(connection, 'login', human['reviewer_id'])
    return token, csrf


def authenticate(connection, token, csrf=None):
    if not token or len(token) > 128:
        raise ReviewDenied
    human = connection.execute('''SELECT r.reviewer_id,r.username,r.subject,s.csrf,s.token_digest
        FROM workflow.review_sessions s JOIN workflow.reviewers r USING(reviewer_id)
        WHERE s.token_digest=%s AND s.expires_at>clock_timestamp() AND r.active
          AND NOT EXISTS(SELECT 1 FROM workflow.review_session_revocations v
                         WHERE v.token_digest=s.token_digest)''', (token_digest(token),)).fetchone()
    if not human or (csrf is not None and not hmac.compare_digest(human['csrf'], csrf)):
        raise ReviewDenied
    return human


def provision(connection, username, subject, projects, password):
    """Administrator-only CLI entry point; the review SQL role has no such grants."""
    import re
    if not re.fullmatch(r'[a-z][a-z0-9_.-]{2,63}', username) or not subject.strip() or len(subject)>128:
        raise ValueError('Invalid trusted human identity')
    reviewer_id = str(uuid4())
    encoded = password_hash(password)
    with connection.transaction():
        connection.execute('INSERT INTO workflow.reviewers(reviewer_id,username,subject,password_hash) VALUES (%s,%s,%s,%s)',
                           (reviewer_id, username, subject, encoded))
        for project in projects:
            connection.execute('INSERT INTO workflow.reviewer_projects(reviewer_id,project_id) VALUES (%s,%s)',
                               (reviewer_id, project))
        audit(connection, 'reviewer_provisioned', 'local-admin', username=username, projects=projects)
    return reviewer_id
