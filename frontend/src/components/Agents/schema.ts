import { z } from "zod"

/** Mirrors AgentCreate/AgentUpdate in app/modules/agents/schemas.py. */
export const agentIdentitySchema = z.object({
  name: z.string().trim().min(1, "Enter a name.").max(128),
  agent_type: z
    .string()
    .trim()
    .min(1, "Enter an agent type.")
    .max(64)
    .regex(
      /^[a-z][a-z0-9_-]*$/,
      "Start with a lowercase letter; then use letters, digits, - or _.",
    ),
})

export type AgentIdentity = z.infer<typeof agentIdentitySchema>

export const AGENT_TYPE_SUGGESTIONS = [
  "generic",
  "printer-bridge",
  "sensor-bridge",
]
