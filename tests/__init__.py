"""Test package. Importing it blocks every real network connection, so no test can send an email."""

import smtplib
import socket


def _blocked(*args, **kwargs):
    raise RuntimeError('network access is blocked in tests')


smtplib.SMTP = _blocked
smtplib.SMTP_SSL = _blocked
socket.create_connection = _blocked
