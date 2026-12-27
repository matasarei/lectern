import { BookOpenText } from "lucide-react";
import type { ReactNode } from "react";

/** The strong light on a page with little on it: it rises from the bottom of the window. Keep it
 * mounted and turn it off, so that it fades to the calm light every page has (index.css). */
export function OpenLight({ on }: { on: boolean }) {
  return <div className="open-light" data-on={on || undefined} aria-hidden data-testid="open-light" />;
}

/** A page with nothing on it yet: Lectern's mark, and one line that says what comes next. */
export function EmptyNote({ children, large = false }: { children: ReactNode; large?: boolean }) {
  return (
    <div className="grid justify-items-center gap-4 text-center" data-testid="empty-note">
      <BookOpenText className="size-10 text-accent md:size-12" strokeWidth={1.25} aria-hidden />
      <p className={large ? "text-3xl font-light tracking-tight text-balance text-ink md:text-4xl" : "max-w-sm text-balance text-ink"}>
        {children}
      </p>
    </div>
  );
}
