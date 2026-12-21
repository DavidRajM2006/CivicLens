import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../api/client";
import type { User } from "../api/types";

/** The signed-in user, or null. The session itself lives in an httpOnly cookie. */
export function useAuth() {
  const client = useQueryClient();
  const query = useQuery<User | null>({
    queryKey: ["me"],
    queryFn: () =>
      api.me().catch((error) => {
        if (error instanceof ApiError && error.status === 401) return null;
        throw error;
      }),
    staleTime: 60_000,
  });
  const user = query.data ?? null;
  return {
    user,
    isLoading: query.isLoading,
    error: query.error,
    retry: () => void query.refetch(),
    isStaff: user?.role === "analyst" || user?.role === "admin",
    signedIn: (next: User) => {
      client.clear();
      client.setQueryData(["me"], next);
    },
    signOut: async () => {
      await api.logout();
      client.clear();
      client.setQueryData(["me"], null);
    },
  };
}
