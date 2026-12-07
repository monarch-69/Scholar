import type { ReactNode } from "react";
import { Link } from "../router";
import type { Route } from "../router";
import type { User } from "../types";
import BrandMark from "./BrandMark";

interface Props {
  user: User;
  page: Route["page"];
  collapsed: boolean;
  onToggle: () => void;
  onFeedback: () => void;
  onSignOut: () => void;
}

const Icon = ({ children }: { children: ReactNode }) => (
  <svg className="side-icon" width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor"
    strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {children}
  </svg>
);

const LINKS = [
  { to: "/", page: "home", label: "Library", icon: <path d="M3.5 3.5h3v13h-3zM8.5 3.5h3v13h-3zM13.4 4.3l2.7-.7 3 12.4-2.7.7z" /> },
  { to: "/ask", page: "ask", label: "Ask", icon: <path d="M3.5 4.5h13v9h-7l-4 3v-3h-2z" /> },
  {
    to: "/papers", page: "papers", label: "Your papers",
    icon: <><path d="M5 2.5h7l3.5 3.5v11.5H5z" /><path d="M12 2.5V6h3.5M10 15V9.5M7.8 11.7 10 9.5l2.2 2.2" /></>,
  },
] as const;

const METRICS = { to: "/metrics", page: "metrics", label: "Metrics", icon: <path d="M3 16.5h14M5 14V9.5M8.7 14V5.5M12.3 14V8M16 14V3.5" /> } as const;

/** The signed-in navigation. Collapsed, it shows icons only; each label
 *  stays in the page for screen readers and shows as a tooltip on hover. */
export default function Sidebar({ user, page, collapsed, onToggle, onFeedback, onSignOut }: Props) {
  const links = user.is_admin ? [...LINKS, METRICS] : LINKS;
  return (
    <aside className="side" aria-label="Sidebar">
      <div className="side-top">
        <Link className="brand side-brand" to="/" data-tip="Scholar">
          <BrandMark />
          <span className="side-label">Scholar</span>
        </Link>
        <button
          type="button"
          className="side-toggle"
          onClick={onToggle}
          aria-expanded={!collapsed}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          data-tip={collapsed ? "Expand" : undefined}
        >
          <Icon><rect x="2.5" y="3.5" width="15" height="13" rx="2" /><path d="M7.5 3.5v13" /></Icon>
        </button>
      </div>

      <div className="side-user" data-tip={user.username}>
        <span className="side-avatar" aria-hidden="true">{user.username.slice(0, 1).toUpperCase()}</span>
        <span className="side-label side-who">
          <b>{user.username}</b>
          <span>{user.email}</span>
        </span>
      </div>

      <nav className="side-nav" aria-label="Main">
        {links.map((l) => (
          <Link
            key={l.to}
            to={l.to}
            className={`side-item${page === l.page ? " on" : ""}`}
            aria-current={page === l.page ? "page" : undefined}
            data-tip={l.label}
          >
            <Icon>{l.icon}</Icon>
            <span className="side-label">{l.label}</span>
          </Link>
        ))}
      </nav>

      <div className="side-foot">
        <button type="button" className="side-item" onClick={onFeedback} data-tip="Give feedback">
          <Icon><rect x="3" y="5" width="14" height="10" rx="1.5" /><path d="m3.5 5.8 6.5 5 6.5-5" /></Icon>
          <span className="side-label">Give feedback</span>
        </button>
        <button type="button" className="side-item" onClick={onSignOut} data-tip="Sign out">
          <Icon><path d="M8 4H4.5v12H8M12 6.5 15.5 10 12 13.5M15.5 10H8" /></Icon>
          <span className="side-label">Sign out</span>
        </button>
      </div>
    </aside>
  );
}
