"""JobScrap CLI Package."""


def main(*args, **kwargs):
    """Invoke the CLI entry point (lazy import avoids runpy double-import warnings)."""
    from jobscrap.cli.main import main as _main

    return _main(*args, **kwargs)


__all__ = ["main"]
