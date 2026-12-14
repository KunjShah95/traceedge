import type { ReactNode } from "react"

import { cn } from "@/lib/utils"

/** Page container: one max width and one gutter scale for every section. */
export function Container({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn("mx-auto w-full max-w-[1200px] px-4 sm:px-6 lg:px-8", className)}>{children}</div>
}

/** Stacked section header. From lg up, headline and lede are each ONE line: keep copy short enough to fit 1136px. */
export function SectionHeader({
  title,
  children,
  className,
}: {
  title: ReactNode
  children?: ReactNode
  className?: string
}) {
  return (
    <div className={cn("max-w-full", className)}>
      <h2 className="text-fade text-3xl leading-[1.1] font-semibold tracking-tight text-balance md:text-[2.5rem] lg:whitespace-nowrap">{title}</h2>
      {children ? <p className="mt-4 max-w-[62ch] text-base leading-relaxed text-muted-foreground md:text-lg lg:max-w-none lg:whitespace-nowrap">{children}</p> : null}
    </div>
  )
}

/** Primary pill CTA as a link. One style for the whole page. */
export function PrimaryLink({
  href,
  children,
  className,
  external,
}: {
  href: string
  children: ReactNode
  className?: string
  external?: boolean
}) {
  return (
    <a
      href={href}
      {...(external ? { target: "_blank", rel: "noreferrer" } : {})}
      className={cn(
        "inline-flex h-11 items-center gap-2 rounded-full bg-primary px-5 text-[0.95rem] font-medium whitespace-nowrap text-primary-foreground shadow-[inset_0_1px_0_rgb(255_255_255/0.25),0_8px_24px_-10px_var(--primary)] transition-[transform,background-color] duration-200 hover:bg-primary/90 active:scale-[0.98]",
        className,
      )}
    >
      {children}
    </a>
  )
}

/** Secondary pill link: hairline border, no fill. */
export function GhostLink({
  href,
  children,
  className,
  external,
}: {
  href: string
  children: ReactNode
  className?: string
  external?: boolean
}) {
  return (
    <a
      href={href}
      {...(external ? { target: "_blank", rel: "noreferrer" } : {})}
      className={cn(
        "inline-flex h-11 items-center gap-2 rounded-full border border-border-strong px-5 text-[0.95rem] font-medium whitespace-nowrap text-foreground transition-[transform,background-color] duration-200 hover:bg-secondary active:scale-[0.98]",
        className,
      )}
    >
      {children}
    </a>
  )
}
