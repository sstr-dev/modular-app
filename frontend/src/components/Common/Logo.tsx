import { Link } from "@tanstack/react-router"
import type { SVGProps } from "react"

import { cn } from "@/lib/utils"
import { ICON_PATH, WORDMARK_GLYPHS, WORDMARK_TRANSFORM } from "./logo-paths"

const BRAND_BLUE = "#339cff"

/** Compact mark for small sizes (sidebar, avatars): filled square with `</>`. */
export function LogoMark({ className, ...props }: SVGProps<SVGSVGElement>) {
  return (
    <svg
      viewBox="0 0 24 24"
      aria-hidden="true"
      className={cn("size-5", className)}
      {...props}
    >
      <rect width="24" height="24" rx="5" fill={BRAND_BLUE} />
      <path
        d="M9 8l-4 4 4 4M15 8l4 4-4 4M13.5 6.5l-3 11"
        fill="none"
        stroke="#fff"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}

/** Detailed icon plus wordmark; the wordmark follows the text color. */
function FullLogo({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 1168.06 256"
      role="img"
      aria-label="sstr-dev"
      className={cn("h-6 w-auto", className)}
    >
      <g transform="scale(.25)">
        <g
          transform="translate(0,1024) scale(0.1,-0.1)"
          fill={BRAND_BLUE}
          stroke="none"
        >
          <path d={ICON_PATH} />
        </g>
      </g>
      <g fill="currentColor" transform={WORDMARK_TRANSFORM}>
        {WORDMARK_GLYPHS.map((glyph) => (
          <path key={glyph.transform} transform={glyph.transform} d={glyph.d} />
        ))}
      </g>
    </svg>
  )
}

interface LogoProps {
  variant?: "full" | "icon"
  className?: string
  asLink?: boolean
}

export function Logo({
  variant = "full",
  className,
  asLink = true,
}: LogoProps) {
  const content =
    variant === "full" ? (
      <FullLogo className={className} />
    ) : (
      <LogoMark className={className} />
    )

  if (!asLink) return content
  return <Link to="/">{content}</Link>
}
