import { cn } from "@/lib/cn";

/** Une carte vide, à la place et à la taille de ce qui arrive : rien ne bouge quand la réponse vient. */
export function Placeholder({ className }: { className: string }) {
  return (
    <div aria-busy="true" className={cn("rounded-card bg-raised p-5", className)}>
      <span className="sr-only">Chargement…</span>
      <Bars />
    </div>
  );
}

/** Deux traits gris, là où viendra le texte. */
export function Bars() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-3">
      <div className="h-4 w-2/5 rounded-full bg-soft" />
      <div className="h-6 w-4/5 rounded-full bg-soft" />
    </div>
  );
}
