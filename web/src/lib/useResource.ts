import { useQuery } from "@tanstack/react-query";
import { api, messageOf } from "./api";

export const resourceKey = (url: string) => ["productbrain", typeof location === "undefined" ? "" : location.origin, url] as const;

export function useResource<T>(url: string, enabled=true) {
  const result = useQuery({
    queryKey:resourceKey(url),enabled,
    queryFn:({signal}) => api<T>(url,{signal}),
  });
  return {
    data:result.data,
    loading:result.isPending,
    refreshing:result.isFetching && !result.isPending,
    error:result.error ? messageOf(result.error) : undefined,
    retry:() => {void result.refetch();},
  };
}
