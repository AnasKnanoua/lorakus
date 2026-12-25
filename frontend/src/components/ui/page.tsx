import type { ReactNode } from "react";

/**
 * Une page qui défile, avec son grand titre dans le contenu. Le bas laisse passer la dernière
 * ligne au-dessus du bouton « Noter » : rien ne se cache dessous.
 */
export function Page({ title, lead, children }: { title: string; lead?: string; children: ReactNode }) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
      <div className="page-enter mx-auto flex max-w-2xl flex-col gap-7 px-4 pb-28 sm:px-6">
        <header className="pt-2">
          <h1 className="text-2xl font-bold text-balance">{title}</h1>
          {lead && <p className="mt-1 text-ink-muted">{lead}</p>}
        </header>
        {children}
      </div>
    </div>
  );
}
