"""Explicit local setup: add only a missing, distinct review SQL credential."""
from pathlib import Path
import os
import secrets
import tempfile


def main():
    root=Path(__file__).resolve().parents[1]
    path=root/'.env'
    if not path.exists():raise SystemExit('Create private .env using docs/quickstart.md first.')
    lines=path.read_text().splitlines()
    existing=[line.partition('=')[2].strip() for line in lines if line.startswith('REVIEW_DB_PASSWORD=')]
    if len(existing)>1:raise SystemExit('Duplicate review settings; inspect .env privately before continuing.')
    if existing and existing[0]:
        print('Existing REVIEW_DB_PASSWORD preserved. Retained-volume passwords are never rotated.')
    else:
        value=secrets.token_hex(32)
        lines=[line for line in lines if not line.startswith('REVIEW_DB_PASSWORD=')]
        fd,name=tempfile.mkstemp(prefix='.env.review-',dir=root)
        try:
            os.fchmod(fd,0o600)
            with os.fdopen(fd,'w') as stream:
                stream.write('\n'.join(lines).rstrip()+'\nREVIEW_DB_PASSWORD='+value+'\n')
                stream.flush();os.fsync(stream.fileno())
            os.replace(name,path)
        finally:
            if os.path.exists(name):os.unlink(name)
        print('Added a new distinct review SQL secret to private ignored .env. No secret printed.')
    print('Next: docker compose build api intake review migrate reviewer-admin')
    print('Then: docker compose up -d --wait db && docker compose run --rm migrate && docker compose up -d --wait')
    print('Provision a human reviewer using docs/approval-quickstart.md; no default user exists.')


if __name__=='__main__':main()
