import { describe, expect, it } from "vitest";
import en from "./locales/en.json";
import privacyEn from "./content/privacy.en.json";

function flatten(o: unknown, prefix = ""): [string, string][] {
  if (typeof o === "string") return [[prefix, o]];
  if (Array.isArray(o)) return o.flatMap((v, i) => flatten(v, `${prefix}.${i}`));
  return Object.entries(o as object).flatMap(([k, v]) => flatten(v, prefix ? `${prefix}.${k}` : k));
}

const sets: [string, [string, string][]][] = [["en.json", flatten(en)], ["privacy.en.json", flatten(privacyEn)]];

describe.each(sets)("copy rules: %s", (_name, all) => {
  it('never says "you have"', () => {
    expect(all.filter(([, v]) => /you have\b/i.test(v) && !/do you have/i.test(v))).toEqual([]);
  });
  it('mentions "diagnosis" only to say the tool is not one', () => {
    for (const [k, v] of all.filter(([, v]) => /diagnos/i.test(v))) expect([k, v]).toEqual([k, expect.stringMatching(/not a (medical )?diagnosis/i)]);
  });
  it("has no em dashes", () => {
    expect(all.filter(([, v]) => /[\u2014\u2013]/.test(v))).toEqual([]);
  });
  it("never claims the photo is stored unconditionally", () => {
    expect(all.filter(([, v]) => /we (will )?(store|keep) your photo\b/i.test(v))).toEqual([]);
  });
});

describe("policy file", () => {
  it("starts with the DRAFT marker and carries placeholders for everything the owner must supply", () => {
    expect(Object.keys(privacyEn)[0]).toBe("draft");
    expect(privacyEn.draft).toBe("DRAFT, needs legal review");
    const text = flatten(privacyEn).map(([, v]) => v).join("\n");
    expect(text.match(/\[\[PLACEHOLDER:/g)!.length).toBeGreaterThan(10);
    for (const needed of ["contact email", "grievance", "retention period", "hosting", "effective date", "reviewer", "Hindi"]) {
      expect(text.toLowerCase()).toContain(needed.toLowerCase());
    }
  });
  it("makes the promises the code keeps, and none it does not", () => {
    const text = flatten(privacyEn).map(([, v]) => v).join(" ").toLowerCase();
    for (const promise of ["not saved", "off by default", "deletion code", "cannot be un-trained", "we do not sell", "trackers"]) {
      expect(text).toContain(promise);
    }
    expect(text).not.toMatch(/anonymi[sz]ed|we may share|third.party advertis|partners/);
  });
});
