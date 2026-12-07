import type { ReactNode } from "react";
import { Link } from "../router";
import type { User } from "../types";
import AuthCard from "./AuthCard";
import BrandMark from "./BrandMark";

interface Props {
  mode: "signin" | "signup";
  reason?: string;
  onSignedIn: (user: User) => void;
}

/** Sign in or create an account, on a page of its own. */
export default function AuthPage({ mode, reason, onSignedIn }: Props) {
  return (
    <AuthShell>
      <AuthCard key={mode} onSignedIn={onSignedIn} reason={reason} initialMode={mode} />
    </AuthShell>
  );
}

/** The sign-in page's frame, also used by the email link pages. */
export function AuthShell({ children }: { children: ReactNode }) {
  return (
    <div className="auth-page">
      <header className="auth-top">
        <Link to="/" className="brand">
          <BrandMark />
          Scholar
        </Link>
        <Link to="/#library" className="btn-text back-link">
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path d="M13 8H3.5M7.5 3.5 3 8l4.5 4.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          back to the library
        </Link>
      </header>
      <main className="auth-main">{children}</main>
    </div>
  );
}
