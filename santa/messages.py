"""Email template (message.txt) and rendering of each player's email."""

from __future__ import annotations

from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path
from string import Template

from santa.config import Settings
from santa.errors import SecretSantaError

SUBJECT_PREFIX = 'subject:'


@dataclass(frozen=True)
class EmailTemplate:
    """A 'Subject: ...' line, a blank line and a body, both with $placeholders."""

    subject: Template
    body: Template

    @classmethod
    def load(cls, path: Path) -> EmailTemplate:
        if not path.is_file():
            raise SecretSantaError(f'Template file not found: {path}')

        first_line, _, body = path.read_text(encoding='utf-8').partition('\n')
        if not first_line.strip().lower().startswith(SUBJECT_PREFIX):
            raise SecretSantaError(f"Template file {path} must start with a line like 'Subject: ...'")

        subject = first_line.strip()[len(SUBJECT_PREFIX) :].strip()
        if not subject:
            raise SecretSantaError(f'Template file {path} has an empty Subject line')
        body = body.strip('\n')
        if not body.strip():
            raise SecretSantaError(f'Template file {path} has no body after the Subject line')
        return cls(subject=Template(subject), body=Template(body))

    def render(self, settings: Settings, giver: str, receiver: str, giver_email: str) -> EmailMessage:
        """Build the email for one giver. Unknown or malformed placeholders raise SecretSantaError."""
        values = {**settings.event, 'giver': giver, 'receiver': receiver}
        try:
            subject = self.subject.substitute(values)
            body = self.body.substitute(values)
        except KeyError as error:
            available = ', '.join(sorted(values))
            raise SecretSantaError(
                f"Unknown placeholder '${error.args[0]}' in template; available: {available}"
            ) from error
        except ValueError as error:
            raise SecretSantaError(f'Invalid placeholder in template: {error}') from error

        message = EmailMessage()
        message['From'] = settings.smtp.sender
        message['To'] = giver_email
        message['Subject'] = subject
        message.set_content(body)
        return message
