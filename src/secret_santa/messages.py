"""Email template (message.txt) and rendering of each player's email."""

from __future__ import annotations

from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path
from string import Template

from secret_santa.config import Settings
from secret_santa.errors import SecretSantaError

SUBJECT_PREFIX = 'subject:'


@dataclass(frozen=True)
class EmailTemplate:
    """A 'Subject: ...' line, a blank line and a body, both with $placeholders.

    A placeholder whose value is empty (e.g. `budget =` in config.ini) is optional: every body line
    that uses it is left out, so a template can say "Your budget is $budget." only when there is one.
    """

    subject: str
    body: str

    @classmethod
    def load(cls, path: Path) -> EmailTemplate:
        if not path.is_file():
            raise SecretSantaError(f'Template file not found: {path}')
        return cls.parse(path.read_text(encoding='utf-8'), source=str(path))

    @classmethod
    def parse(cls, text: str, source: str = 'template') -> EmailTemplate:
        first_line, _, body = text.partition('\n')
        if not first_line.strip().lower().startswith(SUBJECT_PREFIX):
            raise SecretSantaError(f"{source} must start with a line like 'Subject: ...'")

        subject = first_line.strip()[len(SUBJECT_PREFIX) :].strip()
        if not subject:
            raise SecretSantaError(f'{source} has an empty Subject line')
        body = body.strip('\n')
        if not body.strip():
            raise SecretSantaError(f'{source} has no body after the Subject line')
        return cls(subject=subject, body=body)

    @property
    def text(self) -> str:
        """The template as it is stored in the file."""
        return f'Subject: {self.subject}\n\n{self.body}\n'

    def render(self, settings: Settings, giver: str, receiver: str, giver_email: str) -> EmailMessage:
        """Build the email for one giver. Unknown or malformed placeholders raise SecretSantaError."""
        values = {**settings.event, 'giver': giver, 'receiver': receiver}
        empty = {key for key, value in values.items() if not value.strip()}
        body = '\n'.join(line for line in self.body.split('\n') if not _placeholders(line) & empty)
        try:
            subject = Template(self.subject).substitute(values)
            body = Template(body).substitute(values)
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
        message['Subject'] = ' '.join(subject.split())
        message.set_content(body)
        return message


def _placeholders(line: str) -> set[str]:
    return {
        match.group('named') or match.group('braced')
        for match in Template.pattern.finditer(line)
        if match.group('named') or match.group('braced')
    }
