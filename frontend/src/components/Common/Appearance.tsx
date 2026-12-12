import { Link } from "@tanstack/react-router"
import { Monitor, Moon, Palette, Sun } from "lucide-react"

import { IconButton } from "@/components/Common/IconButton"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar"
import { useAppearance } from "@/hooks/useAppearance"
import { MODES, type Theme } from "@/lib/appearance"

type LucideIcon = React.FC<React.SVGProps<SVGSVGElement>>

export const MODE_ICONS: Record<Theme, LucideIcon> = {
  system: Monitor,
  light: Sun,
  dark: Moon,
}

const ModeItems = () => {
  const { change } = useAppearance()
  return MODES.map(({ value, label }) => {
    const Icon = MODE_ICONS[value]
    return (
      <DropdownMenuItem
        key={value}
        data-testid={`${value}-mode`}
        onClick={() => change({ mode: value })}
      >
        <Icon className="mr-2 h-4 w-4" />
        {label}
      </DropdownMenuItem>
    )
  })
}

export const SidebarAppearance = () => {
  const { isMobile } = useSidebar()
  const { appearance } = useAppearance()
  const Icon = MODE_ICONS[appearance.mode]

  return (
    <SidebarMenuItem>
      <DropdownMenu modal={false}>
        <DropdownMenuTrigger asChild>
          <SidebarMenuButton tooltip="Appearance" data-testid="theme-button">
            <Icon className="size-4 text-muted-foreground" />
            <span>Appearance</span>
            <span className="sr-only">Toggle theme</span>
          </SidebarMenuButton>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          side={isMobile ? "top" : "right"}
          align="end"
          className="w-(--radix-dropdown-menu-trigger-width) min-w-56"
        >
          <ModeItems />
          <DropdownMenuSeparator />
          <DropdownMenuItem asChild>
            <Link to="/settings" search={{ tab: "appearance" }}>
              <Palette className="mr-2 h-4 w-4" />
              Colors and corners…
            </Link>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </SidebarMenuItem>
  )
}

/** Mode switch for pages without the sidebar (login, sign-up). */
export const Appearance = () => (
  <div className="flex items-center justify-center">
    <DropdownMenu modal={false}>
      <DropdownMenuTrigger asChild>
        <IconButton
          data-testid="theme-button"
          variant="outline"
          label="Toggle theme"
        >
          <Sun className="h-[1.2rem] w-[1.2rem] rotate-0 scale-100 transition-all dark:-rotate-90 dark:scale-0" />
          <Moon className="absolute h-[1.2rem] w-[1.2rem] rotate-90 scale-0 transition-all dark:rotate-0 dark:scale-100" />
        </IconButton>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <ModeItems />
      </DropdownMenuContent>
    </DropdownMenu>
  </div>
)
