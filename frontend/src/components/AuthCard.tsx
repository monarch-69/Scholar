import { useState } from "react";
import type { FormEvent } from "react";
import { signIn, signUp } from "../api";
import type { User } from "../types";

type Mode = "signin" | "signup";

interface Props {
  onSignedIn: (user: User) => void;
  /** Shown above the form, e.g. why sign-in is needed right now. */
  reason?: string;
  initialMode?: Mode;
}

const PASSWORD_MIN = 10;

export default function AuthCard({ onSignedIn, reason, initialMode = "signin" }: Props) {
  const [mode, setMode] = useState<Mode>(initialMode);
  const [identifier, setIdentifier] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function switchMode(next: Mode) {
    setMode(next);
    setError(null);
    setPassword("");
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setError(null);
    if (mode === "signup" && password.length < PASSWORD_MIN) {
      setError(`Passwords must be at least ${PASSWORD_MIN} characters.`);
      return;
    }
    setBusy(true);
    try {
      const user =
        mode === "signin"
          ? await signIn(identifier.trim(), password)
          : await signUp(username.trim(), email.trim(), password);
      setPassword("");
      onSignedIn(user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="paper auth-card" aria-labelledby="auth-title">
      <div className="paper-running">
        <span>Scholar</span>
        <span>{mode === "signin" ? "Sign in" : "New account"}</span>
      </div>

      <h3 id="auth-title" className="auth-title">
        {mode === "signin" ? "Sign in to your library" : "Create an account"}
      </h3>
      <p className="auth-sub">{reason ?? "You need an account to add papers, search and ask."}</p>

      <div className="auth-tabs" role="tablist" aria-label="Account">
        <button
          type="button"
          role="tab"
          aria-selected={mode === "signin"}
          className={mode === "signin" ? "on" : ""}
          onClick={() => switchMode("signin")}
        >
          Sign in
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "signup"}
          className={mode === "signup" ? "on" : ""}
          onClick={() => switchMode("signup")}
        >
          Create account
        </button>
      </div>

      <form className="auth-form" onSubmit={onSubmit} noValidate>
        {mode === "signin" ? (
          <label className="field">
            <span>Username or email</span>
            <input
              value={identifier}
              onChange={(e) => setIdentifier(e.target.value)}
              autoComplete="username"
              maxLength={254}
              required
            />
          </label>
        ) : (
          <>
            <label className="field">
              <span>Username</span>
              <input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                maxLength={32}
                pattern="[A-Za-z0-9_.\-]{3,32}"
                required
              />
              <small>3 to 32 letters, digits, dot, dash or underscore.</small>
            </label>
            <label className="field">
              <span>Email</span>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                autoComplete="email"
                maxLength={254}
                required
              />
            </label>
          </>
        )}

        <label className="field">
          <span>Password</span>
          <div className="pw-row">
            <input
              type={show ? "text" : "password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={mode === "signin" ? "current-password" : "new-password"}
              maxLength={128}
              required
            />
            <button
              type="button"
              className="btn-text"
              onClick={() => setShow((s) => !s)}
              aria-pressed={show}
            >
              {show ? "hide" : "show"}
            </button>
          </div>
          {mode === "signup" && <small>At least {PASSWORD_MIN} characters.</small>}
        </label>

        {error && (
          <p className="auth-error" role="alert">
            {error}
          </p>
        )}

        <button className="btn btn-primary auth-submit" type="submit" disabled={busy}>
          {busy ? "Please wait…" : mode === "signin" ? "Sign in" : "Create account"}
        </button>
      </form>

      <p className="auth-note">
        Questions and the passages used to answer them are sent to Google
        Gemini. Uploaded papers are shared with everyone signed in to this
        Scholar.
      </p>
    </article>
  );
}
