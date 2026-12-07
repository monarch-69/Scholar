import { useEffect, useState } from "react";
import type { AnchorHTMLAttributes, MouseEvent } from "react";
import { createElement } from "react";

// Each page has its own address so links, refresh and the back button all
// work:  /  (landing, or the library once signed in)   /signin
//        /ask?paper=<id>   /papers   /metrics   /reset?token=   /verify?token=

export type Route =
  | { page: "home" }
  | { page: "signin"; next: string; mode: "signin" | "signup" }
  | { page: "ask"; paper: string | null }
  | { page: "papers" }
  | { page: "metrics" }
  | { page: "reset" | "verify"; token: string };

const CHANGE = "scholar:navigate";

/** Only paths on this site may be used after sign-in, so a crafted link
 *  can't send someone to another site ("//evil.example" or "/\\evil"). */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return "/";
  return next;
}

function parse(): Route {
  const { pathname, search } = window.location;
  const q = new URLSearchParams(search);
  if (pathname === "/signin") {
    return { page: "signin", next: safeNext(q.get("next")), mode: q.get("mode") === "signup" ? "signup" : "signin" };
  }
  if (pathname === "/ask") return { page: "ask", paper: q.get("paper") };
  if (pathname === "/papers" || pathname === "/metrics") return { page: pathname.slice(1) as "papers" | "metrics" };
  if (pathname === "/reset" || pathname === "/verify") {
    return { page: pathname.slice(1) as "reset" | "verify", token: q.get("token") ?? "" };
  }
  return { page: "home" };
}

export function navigate(to: string, { replace = false } = {}): void {
  if (to !== window.location.pathname + window.location.search + window.location.hash) {
    window.history[replace ? "replaceState" : "pushState"](null, "", to);
  }
  window.dispatchEvent(new Event(CHANGE));
  const hash = to.includes("#") ? to.slice(to.indexOf("#") + 1) : "";
  // Wait for the new page to render before scrolling.
  requestAnimationFrame(() => {
    const target = hash ? document.getElementById(hash) : null;
    if (target) target.scrollIntoView({ behavior: "smooth" });
    else window.scrollTo({ top: 0 });
  });
}

/** Where to send someone who must sign in first, returning them here after. */
export function signInPath(next: string, mode: "signin" | "signup" = "signin"): string {
  const q = new URLSearchParams({ next: safeNext(next) });
  if (mode === "signup") q.set("mode", "signup");
  return `/signin?${q}`;
}

export function askPath(paperId?: string | null): string {
  return paperId ? `/ask?paper=${encodeURIComponent(paperId)}` : "/ask";
}

export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(parse);
  useEffect(() => {
    const update = () => setRoute(parse());
    window.addEventListener("popstate", update);
    window.addEventListener(CHANGE, update);
    return () => {
      window.removeEventListener("popstate", update);
      window.removeEventListener(CHANGE, update);
    };
  }, []);
  return route;
}

/** An ordinary link that changes page without reloading. Ctrl/Cmd-click and
 *  middle-click still open a new tab. */
export function Link({ to, onClick, ...rest }: { to: string } & AnchorHTMLAttributes<HTMLAnchorElement>) {
  const handle = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    navigate(to);
  };
  return createElement("a", { ...rest, href: to, onClick: handle });
}
