import type { QueryKey } from "@tanstack/react-query"
import {
  devicesListDevicesQueryKey,
  devicesListFirmwareQueryKey,
  devicesReadDeviceQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { allOf } from "@/lib/queryKeys"

/** Every cached device query: list and details. */
export const deviceKeys: QueryKey[] = [
  allOf(devicesListDevicesQueryKey),
  allOf(devicesReadDeviceQueryKey),
]

/** Uploaded firmware files. */
export const firmwareKeys: QueryKey[] = [allOf(devicesListFirmwareQueryKey)]
