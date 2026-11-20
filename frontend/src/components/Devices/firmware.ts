import type { DeviceFirmwarePublic, DevicePublic } from "@/client"

/** The device firmware serves the signed `/api/v1/ota` request. */
export function supportsUpdates(device: DevicePublic): boolean {
  const actions = device.inventory.actions
  return typeof actions === "string" && actions.split(",").includes("ota")
}

/** Mirrors `check_compatible` in app/modules/devices/firmware.py. */
export function fitsDevice(
  device: DevicePublic,
  item: DeviceFirmwarePublic,
): boolean {
  if (item.kind !== device.kind || item.chip !== device.chip) return false
  const board = device.inventory.board
  return (
    !item.board ||
    typeof board !== "string" ||
    !board ||
    board.slice(0, 64) === item.board
  )
}
