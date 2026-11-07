import { type QueryKey, useQuery } from "@tanstack/react-query"
import { PermissionsService, RolesService } from "@/client"
import {
  permissionsReadPermissionsQueryKey,
  rolesReadRolePermissionsQueryKey,
  rolesReadRolesQueryKey,
  usersReadUserPermissionsQueryKey,
  usersReadUsersQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { fetchAllPages } from "@/lib/pagination"
import { allOf } from "@/lib/queryKeys"

/** Keys to invalidate after roles or permissions change. */
export const rbacKeys: Record<"roles" | "permissions", QueryKey[]> = {
  roles: [
    allOf(rolesReadRolesQueryKey),
    allOf(rolesReadRolePermissionsQueryKey),
  ],
  permissions: [allOf(permissionsReadPermissionsQueryKey)],
}

/** Every role (all pages), cached under the generated list key. */
export function useAllRoles(enabled = true) {
  return useQuery({
    queryKey: [...rolesReadRolesQueryKey(), "all"],
    enabled,
    queryFn: ({ signal }) =>
      fetchAllPages(
        async (skip) =>
          (
            await RolesService.readRoles({
              query: { skip, limit: 200 },
              signal,
            })
          ).data,
      ),
  })
}

/** Every permission (all pages), cached under the generated list key. */
export function useAllPermissions(enabled = true) {
  return useQuery({
    queryKey: [...permissionsReadPermissionsQueryKey(), "all"],
    enabled,
    queryFn: ({ signal }) =>
      fetchAllPages(
        async (skip) =>
          (
            await PermissionsService.readPermissions({
              query: { skip, limit: 200 },
              signal,
            })
          ).data,
      ),
  })
}

/** Keys to invalidate after users, their roles or direct permissions change. */
export const userKeys: QueryKey[] = [
  allOf(usersReadUsersQueryKey),
  allOf(usersReadUserPermissionsQueryKey),
]
