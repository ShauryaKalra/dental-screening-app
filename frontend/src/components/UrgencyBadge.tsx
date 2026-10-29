import { useTranslation } from "react-i18next";
import type { Urgency } from "../types";
import { AlertIcon, CheckIcon, ClockIcon } from "./Icons";

// Words and icon shape carry the meaning; colour only reinforces it, so it reads without colour vision.
const look: Record<Urgency, { cls: string; Icon: () => JSX.Element }> = {
  routine: { cls: "border-ok/60 bg-ok/10 text-ok", Icon: CheckIcon },
  soon: { cls: "border-warn/60 bg-warn/10 text-warn", Icon: ClockIcon },
  urgent: { cls: "border-alert bg-alert/15 text-alert", Icon: AlertIcon },
};

export function UrgencyBadge({ urgency }: { urgency: Urgency }) {
  const { t } = useTranslation();
  const { cls, Icon } = look[urgency];
  return (
    <div className={`flex items-center gap-3 rounded-lg border px-4 py-3 ${cls}`}>
      <Icon />
      <div>
        <p className="font-semibold">{t(`urgency.${urgency}`)}</p>
        <p className="text-sm text-fg">{t(`urgency.${urgency}Hint`)}</p>
      </div>
    </div>
  );
}
