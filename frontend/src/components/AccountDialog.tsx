import type { User } from "../types";
import Modal from "./Modal";

interface Props {
  user: User;
  onClose: () => void;
}

/** The signed-in person's details, opened from the sidebar. */
export default function AccountDialog({ user, onClose }: Props) {
  const joined = user.joined
    ? new Date(user.joined).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" })
    : null;

  return (
    <Modal title="Your account" onClose={onClose} className="account-dialog">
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
    </Modal>
  );
}
