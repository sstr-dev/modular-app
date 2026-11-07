import {
  pluginsListPluginsQueryKey,
  pluginsReadPluginMenuQueryKey,
  pluginsReadPluginSettingsQueryKey,
} from "@/client/@tanstack/react-query.gen"

/** Plugin changes affect the list and the sidebar's plugin apps. */
export const pluginKeys = [
  pluginsListPluginsQueryKey(),
  pluginsReadPluginMenuQueryKey(),
]
/** Installing also changes the plugin folder status. */
export const installKeys = [
  pluginsListPluginsQueryKey(),
  pluginsReadPluginSettingsQueryKey(),
]
