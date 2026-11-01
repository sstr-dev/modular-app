import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { EllipsisVertical, Monitor, Shield } from "lucide-react"
import { useId, useState } from "react"

import {
  type PermissionPublic,
  type PermissionsPublic,
  PermissionsService,
  type RolePublic,
  RolesService,
  type UserWithRolesPublic,
} from "@/client"
import { client } from "@/client/client.gen"
import UserSessions from "@/components/UserSettings/UserSessions"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { LoadingButton } from "@/components/ui/loading-button"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"
import DeleteUser from "./DeleteUser"
import EditUser from "./EditUser"

interface UserActionsMenuProps {
  user: UserWithRolesPublic
}

export const UserActionsMenu = ({ user }: UserActionsMenuProps) => {
  const [open, setOpen] = useState(false)
  const { user: currentUser } = useAuth()
  const [rolesOpen, setRolesOpen] = useState(false)
  const [sessionsOpen, setSessionsOpen] = useState(false)
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [permissionsOpen, setPermissionsOpen] = useState(false)
  const [permissionDraft, setPermissionDraft] = useState<number[] | null>(null)
  const formId = useId()
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const roles = useQuery({
    queryKey: ["admin", "roles", "all"],
    enabled: rolesOpen,
    queryFn: async () => {
      const records: RolePublic[] = []
      let count = 0
      do {
        const { data } = await RolesService.readRoles({
          query: { skip: records.length, limit: 200 },
        })
        records.push(...data.data)
        count = data.count
        if (data.data.length === 0) break
      } while (records.length < count)
      return records
    },
  })
  const mutation = useMutation({
    mutationFn: (roleIds: number[]) =>
      client.put<{ 200: UserWithRolesPublic }, unknown, true>({
        url: "/api/v1/users/{user_id}/roles",
        path: { user_id: user.id },
        body: { role_ids: roleIds },
        headers: { "Content-Type": "application/json" },
        security: [{ scheme: "bearer", type: "http" }],
        throwOnError: true,
      }),
    onSuccess: async () => {
      void queryClient.invalidateQueries({ queryKey: ["currentUser"] })
      setRolesOpen(false)
      showSuccessToast("User roles updated successfully")
      await queryClient.invalidateQueries({ queryKey: ["users"] })
    },
    onError: handleError.bind(showErrorToast),
  })
  const hasChanges =
    selectedIds.length !== user.roles.length ||
    user.roles.some((role) => !selectedIds.includes(role.id))

  const permissions = useQuery({
    queryKey: ["admin", "permissions", "all"],
    enabled: permissionsOpen,
    queryFn: async () => {
      const records: PermissionPublic[] = []
      let count = 0
      do {
        const { data } = await PermissionsService.readPermissions({
          query: { skip: records.length, limit: 200 },
        })
        records.push(...data.data)
        count = data.count
        if (data.data.length === 0) break
      } while (records.length < count)
      return records
    },
  })
  const directPermissions = useQuery({
    queryKey: ["users", user.id, "direct_permissions"],
    enabled: permissionsOpen,
    queryFn: async () => {
      const { data } = await client.get<
        { 200: PermissionsPublic },
        unknown,
        true
      >({
        url: "/api/v1/users/{user_id}/permissions",
        path: { user_id: user.id },
        security: [{ scheme: "bearer", type: "http" }],
        throwOnError: true,
      })
      return data
    },
  })
  const savedPermissions =
    directPermissions.data?.data.map((permission) => permission.id) ?? []
  const selectedPermissions = new Set(permissionDraft ?? savedPermissions)
  const permissionsChanged =
    permissionDraft !== null &&
    (selectedPermissions.size !== savedPermissions.length ||
      savedPermissions.some((id) => !selectedPermissions.has(id)))
  const groups = new Map<string, PermissionPublic[]>()
  for (const permission of permissions.data ?? []) {
    const category = permission.category || "Other"
    groups.set(category, [...(groups.get(category) ?? []), permission])
  }
  const savePermissions = useMutation({
    mutationFn: (ids: number[]) =>
      client.put<{ 200: PermissionsPublic }, unknown, true>({
        url: "/api/v1/users/{user_id}/permissions",
        path: { user_id: user.id },
        body: { permission_ids: ids },
        headers: { "Content-Type": "application/json" },
        security: [{ scheme: "bearer", type: "http" }],
        throwOnError: true,
      }),
    onSuccess: ({ data }) => {
      void queryClient.invalidateQueries({ queryKey: ["currentUser"] })
      queryClient.setQueryData(["users", user.id, "direct_permissions"], data)
      setPermissionDraft(null)
      setPermissionsOpen(false)
      showSuccessToast("Direct user permissions updated successfully")
    },
    onError: handleError.bind(showErrorToast),
  })

  return (
    <>
      <DropdownMenu open={open} onOpenChange={setOpen}>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            aria-label={`Actions for ${user.email}`}
          >
            <EllipsisVertical />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {currentUser?.is_superuser && (
            <DropdownMenuItem
              onSelect={() => {
                setOpen(false)
                setSessionsOpen(true)
              }}
            >
              <Monitor />
              Sessions
            </DropdownMenuItem>
          )}
          <DropdownMenuItem
            onSelect={() => {
              setSelectedIds(user.roles.map((role) => role.id))
              setOpen(false)
              setRolesOpen(true)
            }}
          >
            <Shield />
            Assign roles
          </DropdownMenuItem>
          <DropdownMenuItem
            onSelect={() => {
              setPermissionDraft(null)
              setOpen(false)
              setPermissionsOpen(true)
            }}
          >
            <Shield />
            Assign direct permissions
          </DropdownMenuItem>
          {user.id !== currentUser?.id && (
            <>
              <EditUser user={user} onSuccess={() => setOpen(false)} />
              <DeleteUser id={user.id} onSuccess={() => setOpen(false)} />
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      {currentUser?.is_superuser && (
        <Dialog open={sessionsOpen} onOpenChange={setSessionsOpen}>
          <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-4xl">
            <DialogHeader>
              <DialogTitle>User sessions</DialogTitle>
              <DialogDescription>{user.email}</DialogDescription>
            </DialogHeader>
            {sessionsOpen && <UserSessions key={user.id} userId={user.id} />}
          </DialogContent>
        </Dialog>
      )}
      <Dialog
        open={rolesOpen}
        onOpenChange={(value) => {
          if (!mutation.isPending) setRolesOpen(value)
        }}
      >
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Assign roles</DialogTitle>
            <DialogDescription>
              Select roles for {user.email}. Clear all selections to remove all
              manual role assignments. Automatic OIDC roles remain unchanged.
            </DialogDescription>
          </DialogHeader>
          {!!user.oidc_roles?.length && (
            <section aria-label="Automatic OIDC roles" className="space-y-2">
              <p className="text-sm font-medium">
                Automatic OIDC roles (read-only)
              </p>
              {user.oidc_roles.map((role) => (
                <p
                  key={`${role.provider_id}-${role.id}`}
                  className="text-sm text-muted-foreground"
                >
                  {role.name} · OIDC: {role.provider_slug}
                  {!role.provider_enabled && " · Inactive"}
                </p>
              ))}
            </section>
          )}
          {roles.isPending ? (
            <p role="status">Loading roles…</p>
          ) : roles.isError ? (
            <div role="alert" className="space-y-2">
              <p>Unable to load roles.</p>
              <Button
                variant="outline"
                disabled={roles.isFetching}
                onClick={() => roles.refetch()}
              >
                Retry
              </Button>
            </div>
          ) : (
            <fieldset disabled={mutation.isPending} className="space-y-3">
              <legend className="sr-only">Roles</legend>
              {roles.data.length === 0 && (
                <p className="text-sm text-muted-foreground">
                  No roles available.
                </p>
              )}
              {roles.data.map((role) => (
                <label
                  key={role.id}
                  htmlFor={`${formId}-${role.id}`}
                  className="flex items-start gap-3"
                >
                  <Checkbox
                    id={`${formId}-${role.id}`}
                    className="mt-1"
                    checked={selectedIds.includes(role.id)}
                    onCheckedChange={(checked) => {
                      setSelectedIds((ids) =>
                        checked === true
                          ? [...ids, role.id]
                          : ids.filter((id) => id !== role.id),
                      )
                    }}
                  />
                  <span>
                    <span className="block text-sm font-medium">
                      {role.name}
                    </span>
                    {role.description && (
                      <span className="block text-xs text-muted-foreground">
                        {role.description}
                      </span>
                    )}
                  </span>
                </label>
              ))}
            </fieldset>
          )}
          <DialogFooter>
            <Button
              variant="outline"
              disabled={mutation.isPending}
              onClick={() => setRolesOpen(false)}
            >
              Cancel
            </Button>
            <LoadingButton
              loading={mutation.isPending}
              disabled={!roles.isSuccess || !hasChanges}
              onClick={() => mutation.mutate(selectedIds)}
            >
              Save roles
            </LoadingButton>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <Dialog
        open={permissionsOpen}
        onOpenChange={(value) => {
          if (!savePermissions.isPending) setPermissionsOpen(value)
        }}
      >
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Assign direct permissions</DialogTitle>
            <DialogDescription>
              Manage direct permissions for {user.email}. Checkboxes show only
              direct assignments. Permissions inherited from roles remain
              unchanged.
            </DialogDescription>
          </DialogHeader>
          {permissions.isError || directPermissions.isError ? (
            <div role="alert" className="space-y-2">
              <p>Unable to load permissions.</p>
              <Button
                variant="outline"
                disabled={
                  permissions.isFetching || directPermissions.isFetching
                }
                onClick={() => {
                  void permissions.refetch()
                  void directPermissions.refetch()
                }}
              >
                Retry
              </Button>
            </div>
          ) : permissions.isPending || directPermissions.isPending ? (
            <p role="status">Loading permissions…</p>
          ) : (
            <fieldset
              disabled={savePermissions.isPending}
              className="space-y-5"
            >
              <legend className="sr-only">Direct permissions</legend>
              {groups.size === 0 && (
                <p className="text-sm text-muted-foreground">
                  No permissions available.
                </p>
              )}
              {[...groups]
                .sort(([a], [b]) => a.localeCompare(b))
                .map(([category, records]) => (
                  <div key={category} className="space-y-3">
                    <h3 className="text-sm font-semibold">{category}</h3>
                    {records.map((permission) => (
                      <label
                        key={permission.id}
                        htmlFor={`${formId}-permission-${permission.id}`}
                        className="flex items-start gap-3"
                      >
                        <Checkbox
                          id={`${formId}-permission-${permission.id}`}
                          className="mt-1"
                          checked={selectedPermissions.has(permission.id)}
                          onCheckedChange={(checked) => {
                            const next = new Set(selectedPermissions)
                            if (checked === true) next.add(permission.id)
                            else next.delete(permission.id)
                            setPermissionDraft([...next])
                          }}
                        />
                        <span className="min-w-0">
                          <span className="block break-all font-mono text-xs">
                            {permission.key}
                          </span>
                          {permission.description && (
                            <span className="block text-xs text-muted-foreground">
                              {permission.description}
                            </span>
                          )}
                        </span>
                      </label>
                    ))}
                  </div>
                ))}
            </fieldset>
          )}
          <DialogFooter>
            <Button
              variant="outline"
              disabled={savePermissions.isPending}
              onClick={() => setPermissionsOpen(false)}
            >
              Cancel
            </Button>
            <LoadingButton
              loading={savePermissions.isPending}
              disabled={
                !permissions.isSuccess ||
                !directPermissions.isSuccess ||
                !permissionsChanged
              }
              onClick={() => savePermissions.mutate([...selectedPermissions])}
            >
              Save permissions
            </LoadingButton>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
