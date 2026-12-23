import { useCallback, useRef } from "react";

/**
 * For replies that may arrive late. Call it when a request sets out. What it returns says, once the reply is in,
 * whether that was still the newest one: an older reply must not replace newer news on the screen.
 */
export function useNewest(): () => () => boolean {
  const count = useRef(0);
  return useCallback(() => {
    const mine = ++count.current;
    return () => mine === count.current;
  }, []);
}
