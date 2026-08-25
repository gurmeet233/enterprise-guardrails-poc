import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";

import { SystemStatusPill } from "@/features/layout/SystemStatusPill";
import { cn } from "@/lib/utils";

const NAV_LINKS = [
  { to: "/", label: "Overview" },
  { to: "/dashboard", label: "Dashboard" },
];

interface AppShellProps {
  children: ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  return (
    <div className="flex min-h-screen flex-col bg-background text-foreground">
      <header className="sticky top-0 z-40 border-b border-border bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/80">
        <div className="mx-auto flex h-14 max-w-[1400px] items-center justify-between px-6">
          <div className="flex items-center gap-8">
            <NavLink to="/" className="flex items-center gap-2">
              <span className="flex h-6 w-6 items-center justify-center rounded-[4px] bg-primary text-[11px] font-bold text-primary-foreground">
                G
              </span>
              <span className="text-sm font-semibold tracking-tight">
                Guardrails Gateway
              </span>
            </NavLink>
            <nav className="hidden items-center gap-1 sm:flex">
              {NAV_LINKS.map((link) => (
                <NavLink
                  key={link.to}
                  to={link.to}
                  end
                  className={({ isActive }) =>
                    cn(
                      "rounded-md px-3 py-1.5 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground",
                      isActive && "bg-secondary text-foreground",
                    )
                  }
                >
                  {link.label}
                </NavLink>
              ))}
            </nav>
          </div>
          <SystemStatusPill />
        </div>
      </header>
      <main className="flex-1">{children}</main>
    </div>
  );
}
