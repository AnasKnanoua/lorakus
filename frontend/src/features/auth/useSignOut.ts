import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";

import { logout } from "@/api/auth";
import { forgetShares } from "@/features/capture/share";

/** Se deconnecter : plus rien du compte en memoire ni de partage en attente, puis l'ecran de connexion. */
export function useSignOut(): () => Promise<void> {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  return async () => {
    await logout();
    await forgetShares();
    queryClient.clear(); // y compris l'utilisateur en cache
    await navigate({ to: "/connexion" });
  };
}
