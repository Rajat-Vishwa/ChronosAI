import { ButtonHTMLAttributes } from "react";
import { cn } from "@/lib/utils";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
};

export function Button({ className, variant = "secondary", ...props }: ButtonProps) {
  const variants = {
    primary: "bg-chronos-blue text-white hover:bg-blue-500 border-chronos-blue",
    secondary: "bg-chronos-panel2 text-chronos-text hover:bg-[#1b2130] border-chronos-line",
    ghost: "bg-transparent text-chronos-muted hover:text-chronos-text border-transparent",
    danger: "bg-[#2a1018] text-[#ffb3c7] hover:bg-[#3a1722] border-[#5c2436]"
  };
  return (
    <button
      className={cn(
        "inline-flex h-9 items-center justify-center gap-2 rounded-chronos border px-3 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50",
        variants[variant],
        className
      )}
      {...props}
    />
  );
}

