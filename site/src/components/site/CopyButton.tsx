"use client"

import { useEffect, useRef, useState } from "react"
import { Copy01Icon, Tick02Icon } from "@hugeicons/core-free-icons"

import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { Glyph } from "@/components/ui/glyph"

/**
 * Copy01Icon-to-clipboard pill with transient "Copied" feedback.
 * Falls back to a temporary textarea for non-secure contexts.
 * Timer is cleared on unmount / re-click.
 */
export function CopyButton({ text, className }: { text: string; className?: string }) {
  const [copied, setCopied] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current)
  }, [])

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      const ta = document.createElement("textarea")
      ta.value = text
      ta.style.position = "fixed"
      ta.style.opacity = "0"
      document.body.appendChild(ta)
      ta.select()
      try {
        document.execCommand("copy")
      } catch {
        /* clipboard unavailable in this context */
      }
      ta.remove()
    }
    setCopied(true)
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => setCopied(false), 1600)
  }

  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      onClick={copy}
      aria-live="polite"
      className={cn("gap-1.5 rounded-full bg-card", className)}
    >
      {copied ? <Glyph icon={Tick02Icon} data-icon="inline-start" /> : <Glyph icon={Copy01Icon} data-icon="inline-start" />}
      {copied ? "Copied" : "Copy"}
    </Button>
  )
}
