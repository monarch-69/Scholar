import { useEffect, useRef } from "react";
import type { User } from "../types";

interface Props {
  user: User;
  onClose: () => void;
}

/** The signed-in person's details, opened from the sidebar. */
export default function AccountDialog({ user, onClose }: Props) {
  const closeRef = useRef<HTMLButtonElement>(null);
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCloseRef.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const joined = user.joined
    ? new Date(user.joined).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" })
    : null;

  return (
    <div className="dialog-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="paper dialog account-dialog" role="dialog" aria-modal="true" aria-labelledby="acct-heading">
        <div className="dialog-head">
          <h2 id="acct-heading">Your account</h2>
          <button ref={closeRef} type="button" className="dialog-x" onClick={onClose} aria-label="Close">
            <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
              <path d="M3 3l8 8M11 3l-8 8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
          </button>
        </div>
        <dl className="account-rows">
          <dt>Username</dt>
          <dd>{user.username}</dd>
          <dt>Email</dt>
          <dd>{user.email}</dd>
          {joined && (
            <>
              <dt>Joined</dt>
              <dd>{joined}</dd>
            </>
          )}
          {user.is_admin && (
            <>
              <dt>Role</dt>
              <dd>Admin</dd>
            </>
          )}
        </dl>
      </div>
    </div>
  );
}
