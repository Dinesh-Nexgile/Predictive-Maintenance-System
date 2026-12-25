"""The CLI never accepts passwords on the command line."""

from getpass import getpass

from aimi.core.identity_accounts import create_admin


def prompt_admin(path, username: str) -> str:
    password = getpass("Password (at least 10 characters): ")
    if password != getpass("Confirm password: "):
        raise ValueError("Passwords do not match.")
    return create_admin(path, username, password)
