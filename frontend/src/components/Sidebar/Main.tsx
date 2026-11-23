import { Link as RouterLink, useRouterState } from "@tanstack/react-router"
import { ChevronRight, type LucideIcon } from "lucide-react"
import { type ReactNode, useEffect, useState } from "react"

import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import {
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  useSidebar,
} from "@/components/ui/sidebar"

export type Item = {
  icon: LucideIcon
  title: string
  path?: string
  search?: Record<string, string>
  /** Further paths that mark this item active (e.g. pages below it). */
  activePaths?: string[]
  items?: {
    icon?: LucideIcon
    title: string
    path: string
    search?: Record<string, string>
  }[]
}

interface MainProps {
  items: Item[]
  label?: string
}

type Child = NonNullable<Item["items"]>[number]

/**
 * Opens when its section becomes active (e.g. after navigating there), and
 * otherwise stays as the user toggled it.
 */
function SectionCollapsible({
  active,
  children,
}: {
  active: boolean
  children: ReactNode
}) {
  const [open, setOpen] = useState(active)
  useEffect(() => {
    if (active) setOpen(true)
  }, [active])
  return (
    <Collapsible open={open} onOpenChange={setOpen} asChild>
      {children}
    </Collapsible>
  )
}

export function Main({ items, label }: MainProps) {
  const { isMobile, setOpenMobile } = useSidebar()
  const router = useRouterState()
  const currentPath = router.location.pathname
  const currentSearch = router.location.search as Record<string, unknown>
  const matches = (path?: string, search?: Record<string, string>) =>
    currentPath === path &&
    Object.entries(search ?? {}).every(
      ([key, value]) => currentSearch[key] === value,
    )
  // Search keys that siblings use must match too: "All assets" (no `tab`) is
  // not active on ?tab=locations, where its sibling "Locations" is.
  const isChildActive = (child: Child, siblings: Child[]) =>
    matches(child.path, child.search) &&
    siblings
      .filter((sibling) => sibling.path === child.path)
      .flatMap((sibling) => Object.keys(sibling.search ?? {}))
      .every((key) => (child.search?.[key] ?? undefined) === currentSearch[key])

  const handleMenuClick = () => {
    if (isMobile) setOpenMobile(false)
  }

  return (
    <SidebarGroup>
      {label && <SidebarGroupLabel>{label}</SidebarGroupLabel>}
      <SidebarGroupContent>
        <SidebarMenu className="gap-1">
          {items.map((item) => {
            const isActive =
              matches(item.path, item.search) ||
              item.activePaths?.includes(currentPath) === true ||
              item.items?.some((child) =>
                isChildActive(child, item.items ?? []),
              ) === true
            const hasChildren = !!item.items?.length
            const groupKey = `${item.path ?? item.title}:${JSON.stringify(item.search ?? {})}`
            const menuItem = (
              <SidebarMenuItem key={groupKey}>
                {item.path ? (
                  <SidebarMenuButton
                    tooltip={item.title}
                    isActive={isActive}
                    data-active={isActive || undefined}
                    asChild
                  >
                    <RouterLink
                      to={item.path}
                      search={item.search}
                      onClick={handleMenuClick}
                    >
                      {item.icon && <item.icon />}
                      <span>{item.title}</span>
                    </RouterLink>
                  </SidebarMenuButton>
                ) : hasChildren ? (
                  <CollapsibleTrigger asChild>
                    <SidebarMenuButton
                      tooltip={item.title}
                      isActive={isActive}
                      data-active={isActive || undefined}
                      className="group/trigger"
                    >
                      {item.icon && <item.icon />}
                      <span>{item.title}</span>
                      <ChevronRight className="ml-auto transition-transform group-data-[state=open]/trigger:rotate-90 group-data-[collapsible=icon]:hidden" />
                    </SidebarMenuButton>
                  </CollapsibleTrigger>
                ) : (
                  <SidebarMenuButton
                    tooltip={item.title}
                    data-active={undefined}
                    asChild
                  >
                    <div>
                      {item.icon && <item.icon />}
                      <span>{item.title}</span>
                    </div>
                  </SidebarMenuButton>
                )}
                {hasChildren && item.path && (
                  <CollapsibleTrigger asChild>
                    <SidebarMenuAction
                      aria-label={`Toggle ${item.title}`}
                      className="data-[state=open]:rotate-90"
                    >
                      <ChevronRight />
                    </SidebarMenuAction>
                  </CollapsibleTrigger>
                )}
                {hasChildren && (
                  <CollapsibleContent>
                    <SidebarMenuSub>
                      {item.items?.map((child) => (
                        <SidebarMenuSubItem
                          key={`${child.path}:${JSON.stringify(child.search ?? {})}`}
                        >
                          <SidebarMenuSubButton
                            isActive={isChildActive(child, item.items ?? [])}
                            data-active={
                              isChildActive(child, item.items ?? []) ||
                              undefined
                            }
                            asChild
                          >
                            <RouterLink
                              to={child.path}
                              search={child.search}
                              onClick={handleMenuClick}
                            >
                              {child.icon && <child.icon />}
                              <span>{child.title}</span>
                            </RouterLink>
                          </SidebarMenuSubButton>
                        </SidebarMenuSubItem>
                      ))}
                    </SidebarMenuSub>
                  </CollapsibleContent>
                )}
              </SidebarMenuItem>
            )
            return hasChildren ? (
              <SectionCollapsible key={groupKey} active={isActive}>
                {menuItem}
              </SectionCollapsible>
            ) : (
              menuItem
            )
          })}
        </SidebarMenu>
      </SidebarGroupContent>
    </SidebarGroup>
  )
}
