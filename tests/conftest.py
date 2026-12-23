"""Set up the test settings before any test module imports the app."""

import importlib


def pytest_configure(config):
    importlib.import_module("app_env")
