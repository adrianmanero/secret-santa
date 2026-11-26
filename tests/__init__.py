"""Test package. Importing it blocks SMTP and every network connection except to this machine's own
test servers, so no test can send an email."""

import smtplib
import socket
import sys
from pathlib import Path

# The code lives in src/ (see secret_santa.py); make it importable however the tests are started.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))

LOOPBACK = {'127.0.0.1', 'localhost', '::1'}
_create_connection = socket.create_connection


def _blocked(*args, **kwargs):
    raise RuntimeError('network access is blocked in tests')


def _loopback_only(address, *args, **kwargs):
    if address[0] not in LOOPBACK:
        _blocked()
    return _create_connection(address, *args, **kwargs)


smtplib.SMTP = _blocked
smtplib.SMTP_SSL = _blocked
socket.create_connection = _loopback_only
