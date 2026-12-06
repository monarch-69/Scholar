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
    <div className="auth-page">
      <header className="auth-top">
        <Link to="/" className="brand">
          <BrandMark />
          Scholar
        </Link>
        <Link to="/#library" className="btn-text">
          back to the library
        </Link>
      </header>
      <main className="auth-main">
        <AuthCard key={mode} onSignedIn={onSignedIn} reason={reason} initialMode={mode} />
      </main>
    </div>
  );
}
