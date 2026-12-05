import { useEffect, useRef, type RefObject } from "react";

/** Call `loadMore` when `sentinel` comes within `rootMargin` of `root`. */
export function useInfiniteScroll({ sentinel, root, enabled, loadMore, rootMargin = "400px" }: {
  sentinel: RefObject<HTMLElement | null>;
  root?: RefObject<HTMLElement | null>;
  enabled: boolean;
  loadMore: () => void;
  rootMargin?: string;
}): void {
  const latest = useRef({ enabled, loadMore });
  latest.current = { enabled, loadMore };
  useEffect(() => {
    const target = sentinel.current;
    if (!target) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry?.isIntersecting && latest.current.enabled) latest.current.loadMore();
    }, { root: root?.current ?? null, rootMargin, threshold: 0 });
    observer.observe(target);
    return () => observer.disconnect();
  }, [sentinel, root, rootMargin]);
}
