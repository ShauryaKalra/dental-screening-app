import { describe, expect, it } from "vitest";
import en from "./locales/en.json";

function flatten(o: unknown, prefix = ""): [string, string][] {
  if (typeof o === "string") return [[prefix, o]];
  if (Array.isArray(o)) return o.flatMap((v, i) => flatten(v, `${prefix}.${i}`));
  return Object.entries(o as object).flatMap(([k, v]) => flatten(v, prefix ? `${prefix}.${k}` : k));
}

describe("copy rules", () => {
  const all = flatten(en);
  it('never says "you have"', () => {
    expect(all.filter(([, v]) => /you have\b(?! facial)/i.test(v) && !/do you have/i.test(v))).toEqual([]);
  });
  it('mentions "diagnosis" only to say the tool is not one', () => {
    const hits = all.filter(([, v]) => /diagnos/i.test(v));
    expect(hits.map(([k]) => k).sort()).toEqual(["banner.text", "footer.disclaimer", "landing.consent", "landing.whatNot"]);
    for (const [, v] of hits) expect(v).toMatch(/not a (medical )?diagnosis/i);
  });
});
