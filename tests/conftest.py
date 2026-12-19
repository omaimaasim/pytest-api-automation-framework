"""Root conftest: loads the framework's pytest plugin (fixtures, hooks, reporting).

The plugin is loaded here rather than through a pytest11 entry point so that
coverage measurement starts before the framework is imported.
"""

pytest_plugins = ["apiframework.pytest_plugin"]
