import { Link as RouterLink, useRouterState } from "@tanstack/react-router"
import { ChevronRight, type LucideIcon } from "lucide-react"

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
  const isChildActive = (child: NonNullable<Item["items"]>[number]) =>
    matches(child.path, child.search)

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
              item.items?.some(isChildActive) === true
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
                            isActive={isChildActive(child)}
                            data-active={isChildActive(child) || undefined}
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
              <Collapsible key={groupKey} defaultOpen={isActive} asChild>
                {menuItem}
              </Collapsible>
            ) : (
              menuItem
            )
          })}
        </SidebarMenu>
      </SidebarGroupContent>
    </SidebarGroup>
  )
}
