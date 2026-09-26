"""Coldbrine package.

`main` is imported lazily so model-layer tests can run without Qt installed.
"""


def main():
    from .main import main as _main
    return _main()


__all__ = ["main"]

