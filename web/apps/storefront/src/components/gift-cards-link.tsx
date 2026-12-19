"use client";

import * as storeApi from "@platform/api-client/store";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

/** "Gift cards" in the footer, only when the store sells them online. */
export function GiftCardsLink() {
  const shop = useQuery({
    queryKey: ["/api/v1/store/gift-cards"],
    queryFn: async ({ signal }) => (await storeApi.giftCardsRetrieve({ signal })).data,
    staleTime: 5 * 60_000,
  });
  return shop.data?.available ? <Link href="/gift-cards">Gift cards</Link> : null;
}
