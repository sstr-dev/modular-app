"""Register plugin task functions without starting API plugin instances."""

import inspect
from pathlib import Path

from celery import Celery

from app.modules.plugins import loader
from app.modules.plugins.base import Plugin
from app.modules.plugins.registry import INSTALLED_PLUGINS


def register_tasks(application: Celery, directory: Path) -> None:
    definitions: dict[str, type[Plugin]] = {
        plugin.manifest.id: plugin for plugin in INSTALLED_PLUGINS
    }
    found, errors = loader.discover(directory)
    if errors:
        raise ValueError(f"Invalid plugin packages: {', '.join(sorted(errors))}")
    for plugin_id, (fingerprint, folder, manifest) in found.items():
        if plugin_id in definitions:
            raise ValueError(f"Duplicate plugin ID: {plugin_id}")
        definitions[plugin_id] = loader.load(folder, manifest, fingerprint)
    pending = {}
    for plugin_id, plugin in definitions.items():
        for function in plugin.tasks:
            if not inspect.isfunction(function) or inspect.iscoroutinefunction(
                function
            ):
                raise ValueError("Plugin tasks must be synchronous functions")
            name = f"plugin.{plugin_id}.{function.__name__}"
            if name in application.tasks or name in pending:
                raise ValueError(f"Duplicate plugin task: {name}")
            pending[name] = function
    for name, function in pending.items():
        application.task(name=name, shared=False)(function)
