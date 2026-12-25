import { useQuery } from "@tanstack/react-query";
import { BookOpen, History, Moon, ScanSearch, ShieldCheck, Sun } from "lucide-react";
import { useEffect } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router";
import { api } from "@/lib/api";
import { useTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";
import { ReviewChat } from "../review-chat";

/** One workflow (Scan → Fix → Pull request), its history, and the rules it checks. */
const NAV = [
  { to: "/scan", label: "Scan", icon: ScanSearch, also: ["/fix", "/publish"] },
  { to: "/history", label: "History", icon: History, also: [] },
  { to: "/rules", label: "Rules", icon: BookOpen, also: [] },
];

/** Same mark as the landing page. */
function Logo() {
  return (
    <Link to="/" className="flex shrink-0 items-center gap-2.5" title="Home">
      <span className="grid size-8 place-items-center rounded-lg bg-primary text-white shadow-sm">
        <ShieldCheck className="size-[18px]" />
      </span>
      <span className="hidden text-[15px] font-semibold tracking-tight sm:inline">CloudCostGuard</span>
    </Link>
  );
}

function ApiStatus() {
  const { data, isError, isPending } = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 30_000,
    retry: false,
  });
  const state = isPending ? "checking" : isError ? "offline" : "online";
  return (
    <span
      className="hidden items-center gap-2 rounded-full border border-border bg-card px-2.5 py-1 text-xs text-muted-foreground md:inline-flex"
      title={state === "online" ? `API v${data?.version}` : undefined}
    >
      <span
        className={cn(
          "size-1.5 rounded-full",
          state === "online" && "bg-emerald-500",
          state === "offline" && "bg-red-500",
          state === "checking" && "bg-slate-400",
        )}
      />
      {state === "online" ? "API online" : state === "offline" ? "API offline" : "Connecting…"}
    </span>
  );
}

function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  const dark = theme === "dark";
  return (
    <button
      type="button"
      onClick={() => setTheme(dark ? "light" : "dark")}
      className="grid size-9 cursor-pointer place-items-center rounded-lg border border-border bg-card text-muted-foreground transition hover:text-foreground"
      aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
      title={dark ? "Light mode" : "Dark mode"}
    >
      {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
    </button>
  );
}

const TITLES: Record<string, string> = {
  "": "Scan",
  scan: "Scan",
  fix: "Fix",
  publish: "Pull request",
  history: "History",
  rules: "Rules",
};

export function AppShell() {
  const { pathname } = useLocation();
  const section = pathname.split("/")[1] ?? "";

  useEffect(() => {
    document.title = `${TITLES[section] ?? "Not found"} · CloudCostGuard`;
  }, [section]);

  return (
    <div className="relative min-h-screen">
      {/* The landing page's faint grid, behind the top of every page. */}
      <div className="lp-grid pointer-events-none absolute inset-x-0 top-0 -z-10 h-[420px] dark:opacity-0" />

      <header className="sticky top-0 z-30 border-b border-border bg-background/80 backdrop-blur-lg">
        <div className="mx-auto flex h-16 max-w-7xl items-center gap-3 px-4 sm:gap-6 sm:px-6 lg:px-8">
          <Logo />
          <nav className="flex min-w-0 items-center gap-1 overflow-x-auto" aria-label="Main">
            {NAV.map(({ to, label, icon: Icon, also }) => (
              <NavLink
                key={to}
                to={to}
                aria-label={label}
                title={label}
                className={({ isActive }) =>
                  cn(
                    "flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm font-medium whitespace-nowrap transition-colors",
                    isActive || also.some((p) => pathname.startsWith(p))
                      ? "bg-primary-soft text-primary"
                      : "text-muted-foreground hover:bg-muted hover:text-foreground",
                  )
                }
              >
                <Icon className="size-4" />
                <span className="hidden sm:inline">{label}</span>
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-3">
            <ApiStatus />
            <ThemeToggle />
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-7xl px-4 py-8 sm:px-6 lg:px-8 lg:py-10">
        <Outlet />
      </main>
      {/* The AI assistant reviews the last scan; it shows on every page once a scan exists. */}
      <ReviewChat />
    </div>
  );
}
