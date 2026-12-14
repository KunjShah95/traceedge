import { HugeiconsIcon } from "@hugeicons/react"
import type { ComponentProps } from "react"

/**
 * Site-wide icon wrapper: one family (Hugeicons free), one stroke width.
 * Size via className (e.g. `size-4`); color inherits currentColor.
 */
export function Glyph({ strokeWidth = 1.8, ...props }: ComponentProps<typeof HugeiconsIcon>) {
  return <HugeiconsIcon strokeWidth={strokeWidth} {...props} />
}
