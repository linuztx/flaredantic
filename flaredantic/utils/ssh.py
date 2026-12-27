import shutil


def is_ssh_installed() -> bool:
    """Check if SSH client is installed (cross-platform)"""
    return shutil.which("ssh") is not None
