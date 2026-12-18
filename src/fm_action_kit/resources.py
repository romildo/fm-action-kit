"""Find the canonical resources in a checkout or an installed distribution."""

from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path


def resource_directory(name: str) -> Traversable:
    installed = files("fm_action_kit").joinpath("data", name)
    if installed.is_dir():
        return installed
    checkout = Path(__file__).resolve().parents[2] / name
    if (checkout.parent / "pyproject.toml").is_file() and checkout.is_dir():
        return checkout
    raise FileNotFoundError(f"Bundled resource directory not found: {name}")
