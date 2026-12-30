import { useId, type ReactNode } from "react";

/** Un champ, son nom au-dessus et, s'il est refusé, la raison dessous. */
export function Field({
  label,
  error = false,
  children,
}: {
  label: string;
  error?: string | false;
  children: (id: string, described: { "aria-invalid"?: true; "aria-describedby"?: string }) => ReactNode;
}) {
  const id = useId();
  const errorId = useId();
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <label htmlFor={id} className="text-sm text-ink-muted">
        {label}
      </label>
      {children(id, error ? { "aria-invalid": true, "aria-describedby": errorId } : {})}
      {error && (
        <p id={errorId} role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
