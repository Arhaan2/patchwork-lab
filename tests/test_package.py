"""This import check verifies scaffolding, not a trained agent."""

from patchwork_lab import __version__


def test_package_import() -> None:
    assert __version__ == "0.1.0"
