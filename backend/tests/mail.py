"""Reading what the app emailed, out of Django's test outbox (`mailoutbox`)."""

import re


def password_in(mail) -> str:
    """The password a recipient was sent. The email is the only place it exists in plain
    text, so tests read it from there instead of fixing what the app generates."""
    match = re.search(r"^The password is: (\S+)$", mail.body, re.MULTILINE)
    assert match, mail.body
    return match.group(1)
