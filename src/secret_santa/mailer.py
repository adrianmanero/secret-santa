"""SMTP delivery."""

from __future__ import annotations

import getpass
import os
import smtplib
from collections.abc import Iterator
from contextlib import contextmanager

from secret_santa.config import SmtpSettings
from secret_santa.errors import SecretSantaError

PASSWORD_ENV_VAR = 'SECRET_SANTA_SMTP_PASSWORD'
SSL_PORT = 465


def get_password_from_env() -> str | None:
    return os.environ.get(PASSWORD_ENV_VAR) or None


def get_password(settings: SmtpSettings) -> str:
    """The SMTP password from the environment, else from config.ini, else a prompt."""
    password = get_password_from_env() or settings.password
    if password:
        return password
    try:
        password = getpass.getpass('SMTP password: ')
    except EOFError as error:
        raise SecretSantaError(
            f'Could not read password from tty; set smtp.password in config.ini, {PASSWORD_ENV_VAR}, or run in a terminal'
        ) from error
    if not password:
        raise SecretSantaError(f'Empty password; set {PASSWORD_ENV_VAR} or enter a password')
    return password


@contextmanager
def smtp_connection(settings: SmtpSettings, password: str) -> Iterator[smtplib.SMTP]:
    """Log in (SSL on port 465, STARTTLS otherwise) and always close the connection."""
    try:
        if settings.port == SSL_PORT:
            connection = smtplib.SMTP_SSL(settings.host, settings.port)
        else:
            connection = smtplib.SMTP(settings.host, settings.port)
            connection.starttls()
        connection.login(settings.user, password)
    except smtplib.SMTPAuthenticationError as error:
        raise SecretSantaError(f'SMTP authentication failed: {error}') from error
    except smtplib.SMTPException as error:
        raise SecretSantaError(f'SMTP error: {error}') from error
    except OSError as error:
        raise SecretSantaError(f'Could not connect to SMTP server {settings.host}:{settings.port}: {error}') from error

    try:
        yield connection
    finally:
        try:
            connection.quit()
        except (smtplib.SMTPException, OSError):
            pass
