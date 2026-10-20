import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { SectionHead, Screen, useFocusHeading } from "../components/ui";

interface Block { heading: string; body?: string[]; list?: string[] }

export default function About() {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  const blocks = t("about.blocks", { returnObjects: true }) as Block[];
  return (
    <div className="pt-8 lg:pt-10">
      <Screen title={t("about.title")} headingRef={ref} wide>
        <div className="max-w-[40rem] space-y-8">
          <p className="font-display text-xl leading-snug">{t("about.intro")}</p>
          {blocks.map((b, i) => (
            <section key={b.heading} aria-labelledby={`about-${i}`} className="space-y-3">
              <SectionHead n={String(i + 1).padStart(2, "0")} title={b.heading} id={`about-${i}`} />
              {b.body?.map((p) => <p key={p}>{p}</p>)}
              {b.list && <ul className="list-disc space-y-1.5 pl-5 marker:text-muted">{b.list.map((x) => <li key={x}>{x}</li>)}</ul>}
            </section>
          ))}
          <p><Link to="/privacy" className="font-semibold underline underline-offset-4">{t("about.privacyLink")}</Link></p>
        </div>
      </Screen>
    </div>
  );
}
