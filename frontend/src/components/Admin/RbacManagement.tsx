import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { useId, useState } from "react"

import {
  type PermissionPublic,
  type PermissionsPublic,
  PermissionsService,
  RolesService,
} from "@/client"
import { client } from "@/client/client.gen"
import { DataTable } from "@/components/Common/DataTable"
import { Badge } from "@/components/ui/badge"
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
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"
import { RbacActionsMenu } from "./RbacActionsMenu"

import {
  getRbacColumns,
  type RbacRecord as RecordData,
  type RbacResource as Resource,
} from "./rbac-columns"

const pageSize = 20

function RecordEditor({
  resource,
  record,
  onClose,
}: {
  resource: Resource
  record: RecordData | null
  onClose: () => void
}) {
  const formId = useId()
  const [key, setKey] = useState(record?.key ?? "")
  const [name, setName] = useState(
    record && "name" in record ? record.name : "",
  )
  const [category, setCategory] = useState(
    record && "category" in record ? (record.category ?? "") : "",
  )
  const [description, setDescription] = useState(record?.description ?? "")
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const label = resource === "roles" ? "role" : "permission"
  const mutation = useMutation({
    mutationFn: async () => {
      const common = {
        key: key.trim(),
        description: description.trim() || null,
      }
      if (resource === "roles") {
        const body = { ...common, name: name.trim() }
        if (record) {
          await RolesService.updateRole({ path: { role_id: record.id }, body })
        } else {
          await RolesService.createRole({ body })
        }
      } else {
        const body = { ...common, category: category.trim() || null }
        if (record) {
          await PermissionsService.updatePermission({
            path: { permission_id: record.id },
            body,
          })
        } else {
          await PermissionsService.createPermission({ body })
        }
      }
    },
    onSuccess: async () => {
      void queryClient.invalidateQueries({ queryKey: ["currentUser"] })
      await queryClient.invalidateQueries({ queryKey: ["admin", resource] })
      showSuccessToast(
        `${resource === "roles" ? "Role" : "Permission"} ${record ? "updated" : "created"} successfully`,
      )
      onClose()
    },
    onError: handleError.bind(showErrorToast),
  })

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !mutation.isPending) onClose()
      }}
    >
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {record ? "Edit" : "New"} {label}
          </DialogTitle>
          <DialogDescription>
            {record
              ? "Update the details below."
              : `Create a ${label} with a unique key.`}{" "}
            System status is managed by the server.
          </DialogDescription>
        </DialogHeader>
        <form
          onSubmit={(event) => {
            event.preventDefault()
            mutation.mutate()
          }}
          className="space-y-5"
        >
          <fieldset disabled={mutation.isPending} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor={`${formId}-key`}>Key</Label>
              <Input
                id={`${formId}-key`}
                value={key}
                onChange={(event) => setKey(event.target.value)}
                maxLength={resource === "roles" ? 50 : 100}
                required
                autoFocus
              />
              <p className="text-xs text-muted-foreground">
                Unique identifier for this {label}.
              </p>
            </div>
            {resource === "roles" ? (
              <div className="space-y-2">
                <Label htmlFor={`${formId}-name`}>Name</Label>
                <Input
                  id={`${formId}-name`}
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  maxLength={100}
                  required
                />
              </div>
            ) : (
              <div className="space-y-2">
                <Label htmlFor={`${formId}-category`}>
                  Category (optional)
                </Label>
                <Input
                  id={`${formId}-category`}
                  value={category}
                  onChange={(event) => setCategory(event.target.value)}
                  maxLength={50}
                />
              </div>
            )}
            <div className="space-y-2">
              <Label htmlFor={`${formId}-description`}>
                Description (optional)
              </Label>
              <textarea
                id={`${formId}-description`}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                rows={3}
                className="border-input bg-transparent focus-visible:ring-ring/50 w-full rounded-md border px-3 py-2 text-sm focus-visible:ring-2"
              />
            </div>
            {record?.is_system && (
              <Badge variant="secondary">System {label}</Badge>
            )}
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={mutation.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <LoadingButton
              type="submit"
              loading={mutation.isPending}
              disabled={!key.trim() || (resource === "roles" && !name.trim())}
            >
              Save {label}
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export default function RbacManagement({ resource }: { resource: Resource }) {
  const permissionsId = useId()
  const [page, setPage] = useState(0)
  const [selectedRole, setSelectedRole] = useState<RecordData | null>(null)
  const [permissionDraft, setPermissionDraft] = useState<number[] | null>(null)
  const [editor, setEditor] = useState<{ record: RecordData | null } | null>(
    null,
  )
  const [deleting, setDeleting] = useState<RecordData | null>(null)
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const label = resource === "roles" ? "role" : "permission"
  const title = resource === "roles" ? "Roles" : "Permissions"
  const query = useQuery({
    queryKey: ["admin", resource, page],
    queryFn: async () => {
      const query = { skip: page * pageSize, limit: pageSize }
      return resource === "roles"
        ? (await RolesService.readRoles({ query })).data
        : (await PermissionsService.readPermissions({ query })).data
    },
  })
  const permissionCatalog = useQuery({
    queryKey: ["admin", "permissions", "all"],
    enabled: resource === "roles" && selectedRole !== null,
    queryFn: async () => {
      const permissions: PermissionPublic[] = []
      let count = 0
      do {
        const { data } = await PermissionsService.readPermissions({
          query: { skip: permissions.length, limit: 200 },
        })
        permissions.push(...data.data)
        count = data.count
        if (data.data.length === 0) break
      } while (permissions.length < count)
      return permissions
    },
  })
  const rolePermissions = useQuery({
    queryKey: ["admin", "roles", selectedRole?.id, "permissions"],
    enabled: resource === "roles" && selectedRole !== null,
    queryFn: async () => {
      const { data } = await client.get<
        { 200: PermissionsPublic },
        unknown,
        true
      >({
        url: "/api/v1/roles/{role_id}/permissions",
        path: { role_id: selectedRole!.id },
        security: [{ scheme: "bearer", type: "http" }],
        throwOnError: true,
      })
      return data
    },
  })
  const savedIds =
    rolePermissions.data?.data.map((permission) => permission.id) ?? []
  const selectedIds = new Set(permissionDraft ?? savedIds)
  const hasChanges =
    permissionDraft !== null &&
    (selectedIds.size !== savedIds.length ||
      savedIds.some((id) => !selectedIds.has(id)))
  const permissionGroups = new Map<string, PermissionPublic[]>()
  for (const permission of permissionCatalog.data ?? []) {
    const category = permission.category || "Other"
    const group = permissionGroups.get(category) ?? []
    group.push(permission)
    permissionGroups.set(category, group)
  }
  const savePermissions = useMutation({
    mutationFn: async ({ roleId, ids }: { roleId: number; ids: number[] }) => {
      const { data } = await client.put<
        { 200: PermissionsPublic },
        unknown,
        true
      >({
        url: "/api/v1/roles/{role_id}/permissions",
        path: { role_id: roleId },
        body: { permission_ids: ids },
        headers: { "Content-Type": "application/json" },
        security: [{ scheme: "bearer", type: "http" }],
        throwOnError: true,
      })
      return data
    },
    onSuccess: (data, { roleId }) => {
      void queryClient.invalidateQueries({ queryKey: ["currentUser"] })
      queryClient.setQueryData(["admin", "roles", roleId, "permissions"], data)
      setPermissionDraft(null)
      showSuccessToast("Role permissions updated successfully")
    },
    onError: handleError.bind(showErrorToast),
  })
  const deleteMutation = useMutation({
    mutationFn: async (record: RecordData) => {
      if (resource === "roles") {
        await RolesService.deleteRole({ path: { role_id: record.id } })
      } else {
        await PermissionsService.deletePermission({
          path: { permission_id: record.id },
        })
      }
    },
    onSuccess: async () => {
      void queryClient.invalidateQueries({ queryKey: ["currentUser"] })
      if (query.data?.data.length === 1 && page > 0) setPage(page - 1)
      await queryClient.invalidateQueries({ queryKey: ["admin", resource] })
      showSuccessToast(
        `${resource === "roles" ? "Role" : "Permission"} deleted successfully`,
      )
      setDeleting(null)
      setSelectedRole(null)
      setPermissionDraft(null)
    },
    onError: handleError.bind(showErrorToast),
  })

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold">{title}</h2>
          <p className="text-sm text-muted-foreground">
            Manage{" "}
            {resource === "roles"
              ? "role names and descriptions"
              : "permission keys and categories"}
            .
          </p>
        </div>
        <Button onClick={() => setEditor({ record: null })}>
          <Plus />
          New {label}
        </Button>
      </div>
      <div
        className={
          resource === "roles" ? "grid items-start gap-6 lg:grid-cols-2" : ""
        }
      >
        <div>
          {query.isPending ? (
            <p role="status" className="py-8 text-center text-muted-foreground">
              Loading {resource}…
            </p>
          ) : query.isError ? (
            <div role="alert" className="space-y-3 rounded-lg border p-6">
              <p>Unable to load {resource}.</p>
              <Button
                variant="outline"
                disabled={query.isFetching}
                onClick={() => query.refetch()}
              >
                Retry
              </Button>
            </div>
          ) : (
            <div className="rounded-lg border">
              {resource === "roles" ? (
                <div className="space-y-3 p-4">
                  {query.data.data.length === 0 && (
                    <p className="text-sm text-muted-foreground">
                      No roles found.
                    </p>
                  )}
                  {query.data.data.map((role) => (
                    <div
                      key={role.id}
                      className={`flex items-start gap-3 rounded-lg border p-4 ${selectedRole?.id === role.id ? "border-primary bg-muted/50" : ""}`}
                    >
                      <button
                        type="button"
                        className="min-w-0 flex-1 space-y-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                        aria-pressed={selectedRole?.id === role.id}
                        disabled={
                          savePermissions.isPending ||
                          (hasChanges && selectedRole?.id !== role.id)
                        }
                        onClick={() => {
                          if (selectedRole?.id !== role.id) {
                            setSelectedRole(role)
                            setPermissionDraft(null)
                          }
                        }}
                      >
                        <span className="flex flex-wrap items-center gap-2 font-semibold">
                          {"name" in role ? role.name : role.key}
                          {role.is_system && (
                            <Badge variant="secondary">System</Badge>
                          )}
                        </span>
                        <span className="block break-all font-mono text-xs text-muted-foreground">
                          {role.key}
                        </span>
                        {role.description && (
                          <span className="block text-sm text-muted-foreground">
                            {role.description}
                          </span>
                        )}
                      </button>
                      {!savePermissions.isPending && (
                        <RbacActionsMenu
                          record={role}
                          onEdit={(record) => setEditor({ record })}
                          onDelete={setDeleting}
                        />
                      )}
                    </div>
                  ))}
                </div>
              ) : (
                <DataTable
                  columns={getRbacColumns({
                    resource,
                    onEdit: (record) => setEditor({ record }),
                    onDelete: setDeleting,
                  })}
                  data={query.data.data}
                  manualPagination
                  emptyMessage={`No ${resource} found. Create a ${label} to get started.`}
                />
              )}
              <div className="flex flex-wrap items-center justify-between gap-3 border-t p-4">
                <p className="text-sm text-muted-foreground">
                  {query.data.count} {resource} · Page {page + 1} of{" "}
                  {Math.max(1, Math.ceil(query.data.count / pageSize))}
                </p>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={page === 0 || query.isFetching}
                    onClick={() => setPage(page - 1)}
                  >
                    Previous
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={
                      (page + 1) * pageSize >= query.data.count ||
                      query.isFetching
                    }
                    onClick={() => setPage(page + 1)}
                  >
                    Next
                  </Button>
                </div>
              </div>
            </div>
          )}
        </div>
        {resource === "roles" && (
          <section
            className="space-y-4 rounded-lg border p-4"
            aria-label="Role permissions"
          >
            <h3 className="font-semibold">
              {selectedRole
                ? `Permissions for ${"name" in selectedRole ? selectedRole.name : selectedRole.key}`
                : "Permissions"}
            </h3>
            {!selectedRole ? (
              <p className="text-sm text-muted-foreground">
                Select a role to view and assign its permissions.
              </p>
            ) : permissionCatalog.isError || rolePermissions.isError ? (
              <div role="alert" className="space-y-3">
                <p>Unable to load permissions.</p>
                <Button
                  variant="outline"
                  onClick={() => {
                    void permissionCatalog.refetch()
                    void rolePermissions.refetch()
                  }}
                >
                  Retry
                </Button>
              </div>
            ) : permissionCatalog.isPending || rolePermissions.isPending ? (
              <p role="status">Loading permissions…</p>
            ) : (
              <>
                <p className="text-sm text-muted-foreground">
                  {selectedIds.size} permissions selected. Select a category to
                  toggle all its permissions.
                </p>
                {permissionGroups.size === 0 && (
                  <p className="text-sm text-muted-foreground">
                    No permissions available.
                  </p>
                )}
                <fieldset
                  disabled={savePermissions.isPending}
                  className="space-y-5"
                >
                  <legend className="sr-only">Permission assignments</legend>
                  {[...permissionGroups]
                    .sort(([a], [b]) => a.localeCompare(b))
                    .map(([category, permissions]) => {
                      const selectedCount = permissions.filter((permission) =>
                        selectedIds.has(permission.id),
                      ).length
                      return (
                        <div key={category} className="space-y-3">
                          <label
                            htmlFor={`${permissionsId}-category-${category}`}
                            className="flex items-center gap-2 font-medium"
                          >
                            <Checkbox
                              id={`${permissionsId}-category-${category}`}
                              checked={
                                selectedCount === permissions.length
                                  ? true
                                  : selectedCount > 0
                                    ? "indeterminate"
                                    : false
                              }
                              onCheckedChange={(checked) => {
                                const next = new Set(selectedIds)
                                for (const permission of permissions) {
                                  if (checked === true) next.add(permission.id)
                                  else next.delete(permission.id)
                                }
                                setPermissionDraft([...next])
                              }}
                            />
                            <span className="break-all">{category}</span>
                            <Badge variant="secondary">
                              {selectedCount}/{permissions.length}
                            </Badge>
                          </label>
                          <div className="space-y-3 border-l pl-4">
                            {permissions.map((permission) => (
                              <label
                                key={permission.id}
                                htmlFor={`${permissionsId}-permission-${permission.id}`}
                                className="flex items-start gap-3"
                              >
                                <Checkbox
                                  id={`${permissionsId}-permission-${permission.id}`}
                                  className="mt-1"
                                  checked={selectedIds.has(permission.id)}
                                  onCheckedChange={(checked) => {
                                    const next = new Set(selectedIds)
                                    if (checked === true)
                                      next.add(permission.id)
                                    else next.delete(permission.id)
                                    setPermissionDraft([...next])
                                  }}
                                />
                                <span className="min-w-0">
                                  <span className="block break-all font-mono text-xs">
                                    {permission.key}
                                  </span>
                                  {permission.description && (
                                    <span className="block text-sm text-muted-foreground">
                                      {permission.description}
                                    </span>
                                  )}
                                </span>
                              </label>
                            ))}
                          </div>
                        </div>
                      )
                    })}
                </fieldset>
                {hasChanges && (
                  <p className="text-sm text-muted-foreground">
                    Save or discard changes before selecting another role.
                  </p>
                )}
                <div className="flex flex-wrap gap-2 border-t pt-4">
                  <LoadingButton
                    loading={savePermissions.isPending}
                    disabled={!hasChanges}
                    onClick={() =>
                      savePermissions.mutate({
                        roleId: selectedRole.id,
                        ids: [...selectedIds],
                      })
                    }
                  >
                    Save permissions
                  </LoadingButton>
                  <Button
                    variant="outline"
                    disabled={!hasChanges || savePermissions.isPending}
                    onClick={() => setPermissionDraft(null)}
                  >
                    Discard changes
                  </Button>
                </div>
              </>
            )}
          </section>
        )}
      </div>
      {editor && (
        <RecordEditor
          resource={resource}
          record={editor.record}
          onClose={() => setEditor(null)}
        />
      )}
      <Dialog
        open={deleting !== null}
        onOpenChange={(open) => {
          if (!open && !deleteMutation.isPending) setDeleting(null)
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete {label}</DialogTitle>
            <DialogDescription>
              Delete “{deleting?.key}”? Its assignments will also be removed.
              This action cannot be undone.
            </DialogDescription>
          </DialogHeader>
          {deleting?.is_system && (
            <p className="text-sm text-destructive">
              This is a system {label}. Deleting it may affect existing access.
            </p>
          )}
          <DialogFooter>
            <Button
              variant="outline"
              disabled={deleteMutation.isPending}
              onClick={() => setDeleting(null)}
            >
              Cancel
            </Button>
            <LoadingButton
              variant="destructive"
              loading={deleteMutation.isPending}
              onClick={() => {
                if (deleting) deleteMutation.mutate(deleting)
              }}
            >
              Delete {label}
            </LoadingButton>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
