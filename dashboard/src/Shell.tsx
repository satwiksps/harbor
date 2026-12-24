import { useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  Activity,
  BookOpen,
  LayoutList,
  LogOut,
  MessageSquare,
  Monitor,
  Moon,
  MoreHorizontal,
  PlugZap,
  Scale,
  Settings,
  ShieldCheck,
  Store,
  Sun,
  Users,
} from "lucide-react";
import type { User } from "./api";
import { setTheme, useTheme } from "./theme";
import type { Theme } from "./theme";
import { Mark } from "./ui";

const PAGES = [
  { id: "overview", title: "Overview", icon: LayoutList, daily: true },
  { id: "approvals", title: "Approvals", icon: ShieldCheck, daily: true },
  { id: "activity", title: "Activity", icon: Activity, daily: true },
  { id: "assistant", title: "Assistant", icon: MessageSquare, daily: true },
  { id: "stores", title: "Stores", icon: Store },
  { id: "clients", title: "AI clients", icon: PlugZap },
  { id: "rules", title: "Rules", icon: Scale },
  { id: "people", title: "People", icon: Users, admin: true },
  { id: "settings", title: "Settings", icon: Settings },
] as const;
export type Page = (typeof PAGES)[number]["id"];

// Bookmarks and alerts sent before 1.0 use the earlier names.
const EARLIER: Record<string, Page> = {
  chat: "assistant",
  connections: "stores",
  team: "people",
  audit: "activity",
};

export function currentPage(admin: boolean): Page {
  // Alerts link to one request, as in #approvals/its-id.
  const name = location.hash.slice(1).split("/")[0];
  const page = PAGES.find((item) => item.id === (EARLIER[name] ?? name));
  if (!page) return "overview";
  return "admin" in page && !admin ? "clients" : page.id;
}

export function pageTitle(page: Page) {
  return PAGES.find((item) => item.id === page)!.title;
}

const THEMES: { id: Theme; label: string; icon: typeof Sun }[] = [
  { id: "system", label: "Device", icon: Monitor },
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
];

export function ThemeSwitch() {
  const theme = useTheme();
  const name = useId();
  return (
    <fieldset className="theme-switch">
      <legend className="sr-only">Theme</legend>
      {THEMES.map((item) => (
        <label key={item.id}>
          <input
            className="sr-only"
            type="radio"
            name={name}
            checked={theme === item.id}
            onChange={() => setTheme(item.id)}
          />
          <item.icon size={14} aria-hidden="true" />
          {item.label}
        </label>
      ))}
    </fieldset>
  );
}

function Waiting({ count }: { count: number }) {
  if (!count) return null;
  return (
    <span className="count-waiting">
      {count > 99 ? "99+" : count}
      <span className="sr-only"> waiting</span>
    </span>
  );
}

export function Shell({
  user,
  page,
  waiting,
  onLogout,
  children,
}: {
  user: User;
  page: Page;
  waiting: number;
  onLogout: () => Promise<void>;
  children: ReactNode;
}) {
  const [leaving, setLeaving] = useState(false);
  const more = useRef<HTMLDivElement>(null);
  const pages = PAGES.filter(
    (item) => !("admin" in item) || user.role === "admin",
  );
  const daily = pages.filter((item) => "daily" in item);
  const setup = pages.filter((item) => !("daily" in item));

  const link = (item: (typeof PAGES)[number], className: string) => (
    <a
      key={item.id}
      className={className}
      href={`#${item.id}`}
      aria-current={page === item.id ? "page" : undefined}
      onClick={() => more.current?.hidePopover()}
    >
      <item.icon size={className === "tab" ? 21 : 17} aria-hidden="true" />
      {item.title}
      {item.id === "approvals" && <Waiting count={waiting} />}
    </a>
  );
  const accountMenu = (
    <>
      <p className="menu-email">{user.email}</p>
      <ThemeSwitch />
      <hr />
      <a
        className="menu-item"
        href="https://docs.harbor.satwiksps.site/user-guide/"
        target="_blank"
        rel="noreferrer"
      >
        <BookOpen size={16} aria-hidden="true" />
        Guide
      </a>
      <button
        type="button"
        className="menu-item"
        disabled={leaving}
        onClick={async () => {
          setLeaving(true);
          try {
            await onLogout();
          } finally {
            setLeaving(false);
          }
        }}
      >
        <LogOut size={16} aria-hidden="true" />
        Sign out
      </button>
    </>
  );
  return (
    <div className="shell">
      <a
        className="skip-link"
        href="#main"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById("main")?.focus();
        }}
      >
        Skip to content
      </a>
      <header className="shell-side">
        <a className="shell-brand" href="#overview">
          <Mark />
          Reeve
        </a>
        <nav className="shell-nav" aria-label="Every day">
          {daily.map((item) => link(item, "shell-link"))}
        </nav>
        <nav className="shell-nav" aria-label="Set up">
          {setup.map((item) => link(item, "shell-link"))}
        </nav>
        <button
          type="button"
          className="account-button"
          popoverTarget="account-menu"
        >
          <span className="initial" aria-hidden="true">
            {user.name.slice(0, 1).toUpperCase()}
          </span>
          <span className="account-name">
            <strong>{user.name}</strong>
            <small>{user.role === "admin" ? "Administrator" : "Member"}</small>
          </span>
          <span className="sr-only">Account menu</span>
          <MoreHorizontal size={16} aria-hidden="true" />
        </button>
        <div id="account-menu" className="menu" popover="auto">
          {accountMenu}
        </div>
      </header>
      <main id="main" className="shell-main" tabIndex={-1}>
        <div className="shell-page">{children}</div>
      </main>
      <nav className="tabbar" aria-label="Main">
        {daily.map((item) => link(item, "tab"))}
        <button
          type="button"
          className="tab"
          popoverTarget="more-menu"
          aria-current={
            setup.some((item) => item.id === page) ? "page" : undefined
          }
        >
          <MoreHorizontal size={21} aria-hidden="true" />
          More
        </button>
        <div
          ref={more}
          id="more-menu"
          className="menu menu-more"
          popover="auto"
        >
          {setup.map((item) => link(item, "menu-item"))}
          <hr />
          {accountMenu}
        </div>
      </nav>
    </div>
  );
}
