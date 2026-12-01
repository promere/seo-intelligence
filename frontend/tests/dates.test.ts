import { describe, expect, it } from "vitest";
import { previousPeriod, shiftDate } from "../src/api";

describe("reporting dates", () => {
  it("uses adjacent inclusive periods across month boundaries", () => {
    expect(previousPeriod("2024-02-27", "2024-03-01")).toEqual({
      compare_start: "2024-02-23", compare_end: "2024-02-26",
    });
  });
  it("moves whole calendar days across a leap day", () => {
    expect(shiftDate("2024-03-01", -1)).toBe("2024-02-29");
  });
});
