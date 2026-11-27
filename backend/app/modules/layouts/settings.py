"""Graph settings on the settings page (env variable wins)."""

from pydantic import BaseModel, Field

from app.modules.app_settings import sections
from app.modules.layouts.config import get_settings


class GraphConfig(BaseModel):
    server_layouts: bool = Field(
        default=False,
        title="Store graph layouts on the server",
        description="Positions dragged in a graph (locations, services, "
        "dependencies, agent topology) are saved on the server and shared by "
        "all devices and users who may edit that graph. Off: each browser "
        "keeps its own layout.",
    )


GRAPHS = sections.register(
    sections.Section(
        key="graphs",
        label="Graphs",
        description="How dragged positions in graph views are kept.",
        model=GraphConfig,
        env=get_settings,
        env_names={"server_layouts": "GRAPH_SERVER_LAYOUTS"},
        order=60,
    )
)
