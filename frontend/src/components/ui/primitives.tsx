import type { ComponentProps } from "react";
import { clsx } from "clsx";
import { twMerge } from "tailwind-merge";

export function Card({ className, ...props }: ComponentProps<"section">) {
  return <section data-slot="card" className={twMerge(clsx(
    "rounded-xl border border-border bg-card text-card-foreground shadow-xs", className,
  ))} {...props} />;
}

export function Button({ className, ...props }: ComponentProps<"button">) {
  return <button data-slot="button" className={twMerge(clsx(
    "inline-flex items-center justify-center rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-40",
    className,
  ))} {...props} />;
}
