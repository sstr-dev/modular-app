import { z } from "zod"

const name = z.string().trim().min(1, "Enter a name.").max(128)
const pin = z.string().regex(/^\d{4,8}$/, "Enter 4 to 8 digits.")

/** Mirrors PairingClaim in app/modules/devices/schemas.py. */
export const pairingSchema = z.object({
  code: z
    .string()
    .trim()
    .regex(/^\d{6}$/, "Enter the 6 digits shown on the device."),
  name,
  pin,
})

export type Pairing = z.infer<typeof pairingSchema>

/** Mirrors DeviceUpdate (name only; enabling is a row action). */
export const renameSchema = z.object({ name })

export type Rename = z.infer<typeof renameSchema>

/** Mirrors DevicePin. */
export const pinSchema = z.object({ pin })

export type Pin = z.infer<typeof pinSchema>
