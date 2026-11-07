import { expect, test } from "bun:test"
import { agentIdentitySchema } from "@/components/Agents/schema"

const ok = (name: string, agent_type: string) =>
  agentIdentitySchema.safeParse({ name, agent_type }).success

test("agent identity follows the backend rules", () => {
  expect(ok("Workshop", "generic")).toBe(true)
  expect(ok("Workshop", "printer-bridge")).toBe(true)
  expect(ok("Workshop", "sensor_bridge2")).toBe(true)
  expect(ok("   ", "generic")).toBe(false)
  expect(ok("Workshop", "Printer")).toBe(false)
  expect(ok("Workshop", "2bridge")).toBe(false)
  expect(ok("Workshop", "a".repeat(65))).toBe(false)
  expect(agentIdentitySchema.parse({ name: " A ", agent_type: "x" }).name).toBe(
    "A",
  )
})
