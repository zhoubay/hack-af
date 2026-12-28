"""Resolve a community baseline without ever treating a tag as a branch."""
import re


TARGET = "dev"
DEFAULT = "origin/" + TARGET


def ref(name, *, for_pr=False):
    """Use dev for contributions. Allow explicit main for local reproduction."""
    match = re.fullmatch(r"(?:([A-Za-z0-9][A-Za-z0-9_.-]*)/)?(dev|main)", name)
    if (not match or ".." in name or (match[1] or "").endswith(".lock")
            or (for_pr and match[2] != TARGET)):
        raise ValueError("Use dev or a trusted remote/dev, for example upstream/dev")
    return ("refs/remotes/" if match[1] else "refs/heads/") + name
