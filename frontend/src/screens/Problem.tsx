import { useTranslation } from "react-i18next";
import { Button, Card, Footer, Screen, UrgentBanner, useFocusHeading } from "../components/ui";

export interface ProblemInfo {
  kind: string;                    // key under "problems"
  issues?: string[];               // quality issue codes, for poor_quality
  retry: boolean;                  // true: the same photo can be sent again; false: a new photo is needed
}

export default function Problem({ info, redFlag, onRetry, onRetake, onStartOver }: {
  info: ProblemInfo; redFlag: boolean; onRetry: () => void; onRetake: () => void; onStartOver: () => void;
}) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  const showTips = !info.retry;
  return (
    <Screen title={t(`problems.${info.kind}.title`)} headingRef={ref}>
      {redFlag && <UrgentBanner title={t("redflag.urgentTitle")} body={t("redflag.urgentBody")} />}
      <p>{t(`problems.${info.kind}.body`)}</p>
      {info.issues && info.issues.length > 0 && (
        <ul className="list-disc space-y-1 pl-5 font-semibold">
          {info.issues.map((code) => <li key={code}>{t(`quality.${code}`)}</li>)}
        </ul>
      )}
      {showTips && (
        <Card>
          <p className="font-semibold">{t("retakeTips.title")}</p>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            {(t("retakeTips.items", { returnObjects: true }) as string[]).map((x) => <li key={x}>{x}</li>)}
          </ul>
        </Card>
      )}
      <div className="flex flex-col gap-3">
        {info.retry ? <Button onClick={onRetry}>{t("common.tryAgain")}</Button> : <Button onClick={onRetake}>{t("common.retake")}</Button>}
        <Button variant="ghost" onClick={onStartOver}>{t("common.startOver")}</Button>
      </div>
      <Footer />
    </Screen>
  );
}
