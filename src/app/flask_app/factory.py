"""Construct a standalone or mounted Flask application with module blueprints."""

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config.settings import Settings
from app.modules.registry import DatabaseRegistry, installed_modules


def create_flask_app(settings: Settings | None = None) -> Flask:
    """Load configured modules without opening database or broker connections."""
    settings = settings or Settings()
    application = Flask(__name__)
    application.config["MAX_CONTENT_LENGTH"] = 32768
    application.extensions["settings"] = settings
    modules = installed_modules(settings.modules, role="flask")
    application.extensions["modules"] = {module.name: module for module in modules}
    application.extensions["database_registry"] = DatabaseRegistry(modules)
    if settings.flask_proxy_prefix:
        application.wsgi_app = ProxyFix(application.wsgi_app, x_prefix=1)
    for module in modules:
        if module.blueprint is not None:
            application.register_blueprint(module.blueprint)

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "component": "flask"}

    return application
