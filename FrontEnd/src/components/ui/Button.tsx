import type { ButtonHTMLAttributes } from "react";
import { cn } from "./cn";

type ButtonVariant = "primary" | "secondary" | "danger" | "ghost";

const variantClasses: Record<ButtonVariant, string> = {
  primary:
    "border border-primary bg-primary text-on-primary hover:bg-primary-hover active:bg-primary",
  secondary:
    "border border-line bg-[#1D3629] text-ink hover:border-primary/50 hover:bg-line/40",
  danger:
    "border border-critical/40 bg-[#162A21] text-critical hover:bg-canvas",
  ghost:
    "border border-transparent text-muted hover:bg-[#1D3629] hover:text-ink",
};

export function Button({
  variant = "secondary",
  className,
  disabled,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant }) {
  return (
    <button
      type="button"
      disabled={disabled}
      className={cn(
        "inline-flex min-h-10 items-center justify-center gap-2 rounded-control px-3 text-xs font-medium transition-colors",
        "disabled:cursor-not-allowed disabled:opacity-50",
        variantClasses[variant],
        className
      )}
      {...props}
    >
      {children}
    </button>
  );
}
