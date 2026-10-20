import type { ReactNode } from "react";

// Thin line icons, 1.5px stroke, to match the editorial type.
const base = { width: 22, height: 22, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.5, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;
const wrap = (children: ReactNode) => () => <svg {...base}>{children}</svg>;

export const CheckIcon = wrap(<><circle cx="12" cy="12" r="9" /><path d="m8 12 3 3 5-6" /></>);
export const ClockIcon = wrap(<><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>);
export const AlertIcon = wrap(<><path d="M12 3 2 20h20L12 3Z" /><path d="M12 10v4M12 17.5v.01" /></>);
export const CameraIcon = wrap(<><path d="M4 8h3l2-3h6l2 3h3v11H4V8Z" /><circle cx="12" cy="13" r="3.5" /></>);
export const ImageIcon = wrap(<><rect x="3" y="4" width="18" height="16" rx="2" /><circle cx="9" cy="10" r="1.5" /><path d="m21 16-5-5-8 8" /></>);
export const InfoIcon = wrap(<><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8v.01" /></>);
export const LockIcon = wrap(<><rect x="5" y="11" width="14" height="9" rx="1.5" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></>);
