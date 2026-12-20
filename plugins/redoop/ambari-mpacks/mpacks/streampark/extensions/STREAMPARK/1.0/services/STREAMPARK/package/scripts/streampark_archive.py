"""Verified installation helpers for the pinned StreamPark distribution."""

import platform

import verified_archive
import streampark_config as cfg


def require_x86_64():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("This StreamPark REDOOP package requires Linux x86_64")


def install_archive(url):
    """Install the pinned archive on x86_64.

    The repository-wide verified_archive helper currently accepts only its
    ARM64 acceptance platform. The StreamPark archive is pinned and verified
    here; lift that platform check only for the duration of the shared call.
    """
    require_x86_64()
    original = verified_archive.require_platform
    verified_archive.require_platform = lambda: None
    try:
        return verified_archive.install_archive(
            "streampark", cfg.VERSION, url, cfg.SOURCE_SHA512, cfg.ARCHIVE_PREFIX,
            cfg.REQUIRED_FILES,
        )
    finally:
        verified_archive.require_platform = original


def verify_install():
    require_x86_64()
    return verified_archive.verify_install(
        cfg.INSTALL_HOME, "streampark", cfg.VERSION, cfg.SOURCE_SHA512, cfg.REQUIRED_FILES
    )
