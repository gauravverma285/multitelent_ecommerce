import { describe, expect, it } from "vitest";

import { activeFilterCount, apiQuery, values, withParams } from "./catalog-params";

describe("catalog URL state", () => {
  it("passes only known, well-formed keys to the API", () => {
    const q = new URLSearchParams(
      apiQuery({
        q: " mug ", sort: "price_asc", min_price: "100", max_price: "1e9", in_stock: "1",
        "f.color": ["red", "blue,red"], "f.gsm.min": "180", "f.bad key": "x", evil: "1", page: "2",
      }, { category: "kitchen" }),
    );
    expect(Object.fromEntries(q)).toEqual({
      category: "kitchen", q: "mug", sort: "price_asc", min_price: "100", in_stock: "true",
      "f.color": "red,blue", "f.gsm.min": "180", page: "2", page_size: "24",
    });
  });

  it("ignores unknown sorts and relevance without a query", () => {
    expect(apiQuery({ sort: "random" })).toBe("page_size=24");
    expect(apiQuery({ sort: "relevance" })).toBe("page_size=24");
  });

  it("builds links that reset the page", () => {
    expect(withParams("/c/mugs", { sort: "name", page: "3" }, { sort: "price_desc" })).toBe("/c/mugs?sort=price_desc");
    expect(withParams("/c/mugs", { sort: "name" }, { sort: null })).toBe("/c/mugs");
    expect(values({ a: "x,y", b: undefined }, "a")).toEqual(["x", "y"]);
    expect(activeFilterCount({ "f.color": "red", in_stock: "1", sort: "name" })).toBe(2);
  });
});
