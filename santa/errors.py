"""User-facing errors."""


class SecretSantaError(Exception):
    """An expected problem (bad input, SMTP failure...) reported as one line on stderr."""
