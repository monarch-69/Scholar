import { useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { getMe, resendConfirmation, resetPassword, verifyEmail } from "../api";
import { Link } from "../router";
import type { User } from "../types";
import { AuthShell } from "./AuthPage";

const PASSWORD_MIN = 10;
// The page has the token now; keep it out of the address bar, history and screenshots.
const hideToken = () => window.history.replaceState(window.history.state, "", window.location.pathname);
const errorText = (err: unknown) => (err instanceof Error ? err.message : "Something went wrong. Try again.");

function Card({ title, sub, children }: { title: string; sub: ReactNode; children?: ReactNode }) {
  return (
    <AuthShell>
      <article className="paper auth-card" aria-labelledby="email-title">
        <h3 id="email-title" className="auth-title">{title}</h3>
        <p className="auth-sub">{sub}</p>
        {children}
      </article>
    </AuthShell>
  );
}

/** /reset?token=… from the password-reset email. */
export function ResetPage({ token }: { token: string }) {
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  useEffect(hideToken, []);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (password.length < PASSWORD_MIN) {
      setError(`Passwords must be at least ${PASSWORD_MIN} characters.`);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await resetPassword(token, password);
      setPassword("");
      setDone(true);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <Card title="Password changed" sub="You're signed out everywhere. Sign in with your new password.">
        <Link className="btn btn-primary auth-submit" to="/signin">Sign in</Link>
      </Card>
    );
  }
  return (
    <Card title="Choose a new password" sub="After this, every device signed in to your account is signed out.">
      <form className="auth-form" onSubmit={onSubmit} noValidate>
        <label className="field">
          <span>New password</span>
          <div className="pw-row">
            <input
              type={show ? "text" : "password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="new-password"
              maxLength={128}
              required
            />
            <button type="button" className="btn-text" onClick={() => setShow((s) => !s)} aria-pressed={show}>
              {show ? "hide" : "show"}
            </button>
          </div>
          <small>At least {PASSWORD_MIN} characters.</small>
        </label>
        {error && <p className="auth-error" role="alert">{error}</p>}
        <button className="btn btn-primary auth-submit" type="submit" disabled={busy || !token}>
          {busy ? "Please wait…" : "Change password"}
        </button>
      </form>
    </Card>
  );
}

/** /verify?token=… from the confirmation email. */
export function VerifyPage({ token, onVerified }: { token: string; onVerified: () => void }) {
  const [state, setState] = useState<"working" | "done" | string>("working");
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;      // a link works once; don't send it twice
    started.current = true;
    hideToken();
    verifyEmail(token).then(() => setState("done"), (err: unknown) => setState(errorText(err)));
  }, [token]);

  if (state === "working") return <Card title="Confirming your email…" sub="One moment." />;
  if (state === "done") {
    return (
      <Card title="Email confirmed" sub="Thanks. You can use Scholar now.">
        <button className="btn btn-primary auth-submit" type="button" onClick={onVerified}>Continue</button>
      </Card>
    );
  }
  return (
    <Card title="That link didn't work" sub={state}>
      <Link className="btn btn-primary auth-submit" to="/">Go to Scholar</Link>
    </Card>
  );
}

/** Shown after sign-up until the emailed link is clicked. */
export function ConfirmEmailPage({ user, onConfirmed, onSignOut }: {
  user: User;
  onConfirmed: (user: User) => void;
  onSignOut: () => void;
}) {
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function check() {
    setBusy(true);
    setError(null);
    try {
      const fresh = await getMe();
      if (fresh === null) setError("You're signed out. Sign in again.");
      else if (fresh.email_verified === false) {
        setNote("Not confirmed yet. Open the link in the email we sent (check spam too), or send a new one.");
      } else onConfirmed(fresh);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function resend() {
    setBusy(true);
    setError(null);
    try {
      await resendConfirmation();
      setNote("Sent. Check your inbox, and the spam folder too.");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Confirm your email" sub={<>We sent a link to <b>{user.email}</b>. Click it to start using Scholar.</>}>
      {note && <p className="auth-ok" role="status">{note}</p>}
      {error && <p className="auth-error" role="alert">{error}</p>}
      <button className="btn btn-primary auth-submit" type="button" onClick={() => void check()} disabled={busy}>
        I've confirmed it
      </button>
      <div className="auth-links">
        <button type="button" className="btn-text" onClick={() => void resend()} disabled={busy}>Send the link again</button>
        <button type="button" className="btn-text" onClick={onSignOut}>Sign out</button>
      </div>
    </Card>
  );
}
