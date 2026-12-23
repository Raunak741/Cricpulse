import { MatchCentre } from "@/components/MatchCentre";
import { FIRST } from "@/lib/api";

export default function Page() {
  return (
    <>
      {FIRST.map((href) => (
        <link key={href} rel="preload" as="fetch" crossOrigin="anonymous" href={href} />
      ))}
      <MatchCentre />
    </>
  );
}
