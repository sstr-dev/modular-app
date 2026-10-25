"""Import reviewed plugin classes here; install dependencies during deployment."""

from app.modules.plugins.base import Plugin
from app.modules.plugins.examples.activity_bridge import ActivityBridge

# Built-in plugins. User packages are discovered dynamically from PLUGINS_DIR.
INSTALLED_PLUGINS: tuple[type[Plugin], ...] = (ActivityBridge,)
