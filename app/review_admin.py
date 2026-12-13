"""Explicit local administrator CLI. Never installed as a review HTTP route."""
import argparse
import getpass
import sys

import psycopg
from psycopg.rows import dict_row
from .review_auth import audit, provision
from .workflow_store import workflow_parameters


class SetupError(ValueError):
    """Fixed administrator guidance; never include credential or driver text."""


def error_message(error):
    if isinstance(error, SetupError):
        return str(error)
    if isinstance(error, psycopg.errors.UniqueViolation):
        return 'Username or canonical human identity already exists; use the existing account or a different verified human.'
    if isinstance(error, psycopg.errors.UndefinedTable):
        return 'Review schema is missing; run docker compose run --rm migrate first.'
    if isinstance(error, psycopg.errors.InsufficientPrivilege):
        return 'Administrator permissions are missing; use the reviewer-admin Compose service.'
    if isinstance(error, psycopg.OperationalError):
        return 'Administrator database login failed; check service health and retained-volume credentials privately.'
    if isinstance(error, EOFError):
        return 'Password input ended early; run the command in an interactive terminal and enter it twice.'
    # Only fixed validation messages from our own provisioning code are safe.
    known = {
        'Use a password of 16 to 1024 UTF-8 bytes':
            'Password must contain 16 to 1024 UTF-8 bytes (at least 16 ASCII characters). Enter the same password twice.',
        'Invalid trusted human identity':
            'Use a lowercase username of 3 to 64 characters and a nonblank verified human subject of at most 128 characters.',
    }
    if isinstance(error, ValueError) and str(error) in known:
        return known[str(error)]
    return 'Reviewer setup failed; check trusted identity, project, password and administrator configuration.'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    create=commands.add_parser('create-user')
    create.add_argument('--username',required=True)
    create.add_argument('--subject',required=True,help='Trusted canonical human identity; never use an alias to bypass self-review checks')
    create.add_argument('--project',action='append',required=True)
    for action in ('grant','revoke'):
        cmd=commands.add_parser(action);cmd.add_argument('--username',required=True);cmd.add_argument('--project',required=True)
    disable=commands.add_parser('disable-user');disable.add_argument('--username',required=True)
    args=parser.parse_args()
    with psycopg.connect(**workflow_parameters(),autocommit=True,row_factory=dict_row) as connection:
        if args.command=='create-user':
            if args.subject == 'VERIFIED_HUMAN_SUBJECT':
                raise SetupError('Replace VERIFIED_HUMAN_SUBJECT with the independently verified human identity; do not use a placeholder or an alias.')
            for project in args.project:
                check_independence(connection,args.subject,project)
            if connection.execute('SELECT 1 FROM workflow.reviewers WHERE username=%s',(args.username,)).fetchone():
                raise SetupError('Username already exists; sign in with that account or use a different verified reviewer.')
            password=getpass.getpass('New human password (16+ UTF-8 bytes; 16 ASCII characters): ')
            if password!=getpass.getpass('Repeat password: '):
                raise SetupError('Passwords did not match. Retry and enter the same password twice; no account was created.')
            provision(connection,args.username,args.subject,args.project,password)
        else:
            human=connection.execute('SELECT reviewer_id,subject FROM workflow.reviewers WHERE username=%s',(args.username,)).fetchone()
            if not human:raise SetupError('Reviewer account does not exist; create the verified human account first.')
            with connection.transaction():
                if args.command=='disable-user':
                    connection.execute('UPDATE workflow.reviewers SET active=false WHERE reviewer_id=%s',(human['reviewer_id'],))
                elif args.command=='grant':
                    check_independence(connection,human['subject'],args.project)
                    connection.execute('''INSERT INTO workflow.reviewer_projects VALUES (%s,%s,true)
                        ON CONFLICT(reviewer_id,project_id) DO UPDATE SET active=true''',(human['reviewer_id'],args.project))
                else:
                    connection.execute('UPDATE workflow.reviewer_projects SET active=false WHERE reviewer_id=%s AND project_id=%s',
                                       (human['reviewer_id'],args.project))
                audit(connection,'membership_'+args.command,'local-admin',getattr(args,'project',None),username=args.username)
    print('Reviewer configuration saved. Passwords were not printed; existing run state was not changed.')


def check_independence(connection,subject,project):
    row=connection.execute('SELECT principal_id,config FROM workflow.projects WHERE project_id=%s',(project,)).fetchone()
    if not row:
        raise SetupError('Project is not registered; use its generic registry project ID, not a Linear team or Windmill workspace name.')
    if subject in (row['principal_id'],row['config']['owner_id']):
        raise SetupError('Self-review is denied. Use a genuinely independent reviewer; do not change the same human to an alias.')


def cli():
    try:
        main()
    except (ValueError,psycopg.Error,EOFError) as error:
        print(error_message(error),file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    sys.exit(cli())
