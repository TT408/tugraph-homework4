"""Create a local application administrator through a hidden password prompt."""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.accounts import create_user

if __name__ == '__main__':
    name = input('Administrator username: ').strip()
    password = getpass.getpass('Password (at least 12 characters): ')
    if password != getpass.getpass('Confirm password: '):
        raise SystemExit('Passwords differ; no account created.')
    create_user(name, password, 'admin')
    print('Local administrator created; credentials were not written to source files.')
