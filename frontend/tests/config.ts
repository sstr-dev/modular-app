import { readFileSync } from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"
import dotenv from "dotenv"

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)

dotenv.config({ path: path.join(__dirname, "../../.env") })

function getEnvVar(name: string): string {
  const value = process.env[name]
  if (!value) {
    throw new Error(`Environment variable ${name} is undefined`)
  }
  return value
}

/**
 * A secret from `NAME_FILE` (preferred, like the backend bootstrap) or `NAME`.
 * Relative file paths resolve from backend/, where the backend reads them.
 */
function getSecret(name: string): string {
  const file = process.env[`${name}_FILE`]
  if (file) {
    const content = readFileSync(
      path.resolve(__dirname, "../../backend", file),
      "utf-8",
    )
    return content.replace(/\r?\n$/, "")
  }
  return getEnvVar(name)
}

export const firstSuperuser = getEnvVar("FIRST_SUPERUSER")
export const firstSuperuserPassword = getSecret("FIRST_SUPERUSER_PASSWORD")
