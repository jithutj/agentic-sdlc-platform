"""Safe CLI diagnostics: distinguish failed checks without echoing credentials."""
from contextlib import contextmanager
from types import SimpleNamespace
import psycopg
import pytest
from app import review_admin


@pytest.mark.parametrize('error,expected',[
    (ValueError('Use a password of 16 to 1024 UTF-8 bytes'),'16 to 1024 UTF-8 bytes'),
    (ValueError('Invalid trusted human identity'),'lowercase username'),
    (psycopg.errors.UniqueViolation('synthetic-sensitive-driver-details'),'already exists'),
    (psycopg.errors.UndefinedTable('synthetic-sensitive-driver-details'),'schema is missing'),
    (psycopg.errors.InsufficientPrivilege('synthetic-sensitive-driver-details'),'permissions are missing'),
    (psycopg.OperationalError('synthetic-sensitive-driver-details'),'database login failed'),
    (EOFError('synthetic-sensitive-driver-details'),'interactive terminal'),
    (ValueError('synthetic-sensitive-driver-details'),'Reviewer setup failed'),
])
def test_safe_cli_failure_message(monkeypatch,capsys,error,expected):
    def fail():raise error
    monkeypatch.setattr(review_admin,'main',fail)
    assert review_admin.cli()==1
    output=capsys.readouterr()
    assert expected in output.err
    assert 'synthetic-sensitive-driver-details' not in output.err
    assert not output.out


def configure(monkeypatch,passwords,registered=True,subject='human:independent-reviewer'):
    class Connection:
        def execute(self,query,params):
            value=({'principal_id':'alpha-connector','config':{'owner_id':'human:owner'}} if registered else None) if 'workflow.projects' in query else None
            return SimpleNamespace(fetchone=lambda:value)
    @contextmanager
    def connect(**params):yield Connection()
    monkeypatch.setattr(review_admin.psycopg,'connect',connect)
    monkeypatch.setattr(review_admin,'workflow_parameters',lambda:{})
    monkeypatch.setattr('sys.argv',['reviewer-admin','create-user','--username','reviewer','--subject',subject,'--project','alpha'])
    entered=[]
    def hidden(prompt):
        entered.append(prompt)
        return next(passwords)
    monkeypatch.setattr(review_admin.getpass,'getpass',hidden)
    return entered


def test_short_password_reports_rule_without_disclosing_it(monkeypatch,capsys):
    configure(monkeypatch,iter(['short','short']))
    assert review_admin.cli()==1
    error=capsys.readouterr().err
    assert '16 to 1024 UTF-8 bytes' in error and 'short' not in error


def test_mismatch_identifies_failure_without_disclosing_input(monkeypatch,capsys):
    configure(monkeypatch,iter(['synthetic-first-password','synthetic-second-password']))
    assert review_admin.cli()==1
    error=capsys.readouterr().err
    assert 'did not match' in error
    assert 'synthetic-first-password' not in error and 'synthetic-second-password' not in error


@pytest.mark.parametrize('registered,subject,expected',[
    (False,'human:independent-reviewer','not registered'),
    (True,'human:owner','Self-review is denied'),
    (True,'VERIFIED_HUMAN_SUBJECT','Replace VERIFIED_HUMAN_SUBJECT'),
])
def test_configuration_failure_precedes_password_prompt(monkeypatch,capsys,registered,subject,expected):
    entered=configure(monkeypatch,iter([]),registered=registered,subject=subject)
    assert review_admin.cli()==1
    assert expected in capsys.readouterr().err
    assert entered==[]
