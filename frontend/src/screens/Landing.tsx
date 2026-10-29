import { useTranslation } from "react-i18next";
import { Button, useFocusHeading } from "../components/ui";

export default function Landing({ onStart }: { onStart: () => void }) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  const how = t("landing.how", { returnObjects: true }) as { title: string; body: string }[];
  return (
    <section className="rise grid gap-12 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] lg:items-center lg:gap-16">
      <div className="space-y-7">
        <h1 ref={ref} tabIndex={-1} className="max-w-[14ch] text-[2.6rem] leading-[1.02] sm:text-6xl">{t("landing.title")}</h1>
        <p className="max-w-[34rem] font-display text-2xl leading-snug">{t("landing.what")}</p>
        <p className="max-w-[34rem] text-muted">{t("landing.whatNot")}</p>
        <Button onClick={onStart} className="w-full sm:w-auto sm:min-w-48">{t("common.begin")}</Button>
      </div>
      <div className="rounded-lg border border-line bg-panel p-6">
        <h2 className="text-xl">{t("landing.howTitle")}</h2>
        <ol className="mt-5 space-y-5">
          {how.map((h, i) => (
            <li key={h.title} className="flex gap-4">
              <span aria-hidden className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-accent font-mono text-sm text-accent">{i + 1}</span>
              <div>
                <p className="font-semibold">{h.title}</p>
                <p className="text-sm text-muted">{h.body}</p>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
