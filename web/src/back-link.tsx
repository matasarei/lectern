import { Link } from "@tanstack/react-router";
import { ChevronRight, Folders, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

/** The way back up the app: a link (it leads to a page), shown as a control. The icon is
 * hidden from screen readers, so the link's name is its text. */
export function BackLink({
  to,
  icon: Icon = Folders,
  children,
}: {
  to: "/projects" | "/settings/models";
  icon?: LucideIcon;
  children: ReactNode;
}) {
  return (
    <Link to={to} className="back-link">
      <Icon className="size-4 shrink-0" aria-hidden />
      {children}
    </Link>
  );
}

/** Between the way back and where one is: "Projects › Harbour Street lease". */
export function BackSeparator() {
  return <ChevronRight className="size-4 shrink-0 text-muted" aria-hidden />;
}
