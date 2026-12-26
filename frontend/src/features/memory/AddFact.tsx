import { useQueryClient } from "@tanstack/react-query";

import { addFact } from "@/api/memory";

import { FactEditor } from "./FactEditor";

/** Ajouter un souvenir (bouton de la page Mémoire). Écrit par lui : confirmé d'office. */
export function AddFact({ onDone }: { onDone: (said: string) => void }) {
  const queryClient = useQueryClient();
  return (
    <FactEditor
      submitLabel="Ajouter"
      onSubmit={async (content, category) => {
        await addFact(content, category);
        onDone("Souvenir ajouté");
        await queryClient.invalidateQueries({ queryKey: ["memory"] });
      }}
    />
  );
}
