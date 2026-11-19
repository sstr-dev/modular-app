import type { QueryKey } from "@tanstack/react-query"
import {
  devicesListDevicesQueryKey,
  devicesReadDeviceQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { allOf } from "@/lib/queryKeys"

/** Every cached device query: list and details. */
export const deviceKeys: QueryKey[] = [
  allOf(devicesListDevicesQueryKey),
  allOf(devicesReadDeviceQueryKey),
]
