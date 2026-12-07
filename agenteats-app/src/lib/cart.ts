import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";
import { dishById } from "./catalog.ts";
import { DEFAULT_DELIVERY_AREA } from "./menu.ts";
import { discountFor, promoByCode } from "./promos.ts";
import {
  isPreparedOrderLab,
  matchesPreparedOrder,
  PREPARED_ORDERS,
  PREPARED_PROMO_CODE,
  type OrderLabContext,
  type PreparedOrderLab,
} from "./prepared-orders.ts";
import type { StorefrontOrder } from "./workshop/storefront-live.ts";

export interface CartLine {
  dishId: string;
  qty: number;
}

export type PlacedOrder = StorefrontOrder;
export type OrderHydration =
  | { state: "loading" }
  | { state: "available" }
  | { state: "empty" }
  | { state: "unavailable"; reason: string };

interface CartState {
  lines: CartLine[];
  address: string;
  promo: string | null;
  promoError: string | null;
  order: PlacedOrder | null;
  newOrderDraft: boolean;
  orderHydration: OrderHydration;
  checkoutAttempt: { fingerprint: string; key: string; lab?: PreparedOrderLab | null } | null;
  preparedLab: PreparedOrderLab | null;
  orderLabContext: OrderLabContext | null;
  prepareCart: (
    lab: PreparedOrderLab,
    options?: { replace?: boolean },
  ) => "prepared" | "confirmation-required";
  checkoutRequestId: (fingerprint: string) => string;
  add: (dishId: string, qty?: number) => void;
  setQty: (dishId: string, qty: number) => void;
  remove: (dishId: string) => void;
  clear: () => void;
  startNewOrder: () => void;
  setAddress: (address: string) => void;
  applyPromo: (code: string) => boolean;
  clearPromo: () => void;
  setOrder: (order: PlacedOrder) => void;
  setOrderHydration: (hydration: OrderHydration) => void;
  recordOrder: (order: PlacedOrder, requestId?: string) => void;
}

/* The bag lives in sessionStorage: per tab, so two participants on one machine
 * never share a bag, and it survives the reload or sign-in redirect that used to
 * empty it mid-introduction. The order itself is backend-owned and hydrated on
 * load, so it is deliberately not persisted here. */
export const useCart = create<CartState>()(
  persist(
    (set, get) => ({
      lines: [],
      address: DEFAULT_DELIVERY_AREA,
      /* Promotions are optional storefront choices, not incident controls. */
      promo: null,
      promoError: null,
      order: null,
      newOrderDraft: false,
      orderHydration: { state: "loading" },
      checkoutAttempt: null,
      preparedLab: null,
      orderLabContext: null,
      prepareCart: (lab, options) => {
        const state = get();
        const preset = PREPARED_ORDERS[lab];
        const promo = promoByCode(PREPARED_PROMO_CODE)?.code ?? null;
        const identical = matchesPreparedOrder(lab, state.lines, state.address, state.promo);
        if (state.lines.length > 0 && !identical && !options?.replace) {
          return "confirmation-required";
        }
        set({
          lines: [{ dishId: preset.dishId, qty: 1 }],
          address: preset.area,
          promo,
          promoError: null,
          preparedLab: lab,
          newOrderDraft: true,
          /* Attaching the workshop to an identical generic bag must keep its retry key.
           * The hint belongs to that same pending request, never a replaced bag's request.
           * A bag that gains the promotion is a different order, so it gets a new key. */
          checkoutAttempt:
            identical && state.promo === promo && state.checkoutAttempt
              ? { ...state.checkoutAttempt, lab: state.checkoutAttempt.lab ?? lab }
              : null,
        });
        return "prepared";
      },
      checkoutRequestId: (fingerprint) => {
        const previous = get().checkoutAttempt;
        if (previous?.fingerprint === fingerprint) return previous.key;
        const key = crypto.randomUUID();
        const lab = get().preparedLab;
        set({ checkoutAttempt: { fingerprint, key, lab: isPreparedOrderLab(lab) ? lab : null } });
        return key;
      },
      add: (dishId, qty = 1) => {
        const lines = [...get().lines];
        const i = lines.findIndex((l) => l.dishId === dishId);
        if (i >= 0) lines[i] = { ...lines[i], qty: lines[i].qty + qty };
        else lines.push({ dishId, qty });
        set({ lines, checkoutAttempt: null });
      },
      setQty: (dishId, qty) => {
        const current = get().lines.find((line) => line.dishId === dishId);
        if (!current || current.qty === qty) return;
        if (qty <= 0) {
          const lines = get().lines.filter((l) => l.dishId !== dishId);
          set({
            lines,
            checkoutAttempt: null,
            preparedLab: lines.length ? get().preparedLab : null,
          });
          return;
        }
        set({
          lines: get().lines.map((l) => (l.dishId === dishId ? { ...l, qty } : l)),
          checkoutAttempt: null,
        });
      },
      remove: (dishId) => {
        if (get().lines.some((line) => line.dishId === dishId)) {
          const lines = get().lines.filter((l) => l.dishId !== dishId);
          set({
            lines,
            checkoutAttempt: null,
            preparedLab: lines.length ? get().preparedLab : null,
          });
        }
      },
      clear: () => set({ lines: [], preparedLab: null, checkoutAttempt: null }),
      startNewOrder: () => {
        set({
          lines: [],
          promo: null,
          promoError: null,
          newOrderDraft: true,
          checkoutAttempt: null,
          preparedLab: null,
        });
      },
      setAddress: (address) => {
        if (address !== get().address) set({ address, checkoutAttempt: null });
      },
      applyPromo: (code) => {
        const promo = promoByCode(code);
        if (!promo) {
          set({ promoError: "Code not recognized. Your current offer is unchanged." });
          return false;
        }
        set({
          promo: promo.code,
          promoError: null,
          checkoutAttempt: get().promo === promo.code ? get().checkoutAttempt : null,
        });
        return true;
      },
      clearPromo: () =>
        set({
          promo: null,
          promoError: null,
          checkoutAttempt: get().promo === null ? get().checkoutAttempt : null,
        }),
      setOrder: (order) => set({ order, orderHydration: { state: "available" } }),
      setOrderHydration: (orderHydration) => set({ orderHydration }),
      recordOrder: (order, requestId) => {
        const attempt = get().checkoutAttempt;
        /* A late response is still a confirmed order, but cannot empty a newer bag or borrow
         * its lab. Only the request that captured the intent may attach that return path. */
        if (requestId !== undefined && attempt?.key !== requestId) {
          const previous = get().order;
          if (
            previous &&
            (previous.id === order.id ||
              Date.parse(previous.placed_at) >= Date.parse(order.placed_at))
          )
            return;
          set({ order, orderHydration: { state: "available" }, orderLabContext: null });
          return;
        }
        const lab = requestId !== undefined ? attempt?.lab : null;
        set({
          order,
          checkoutAttempt: null,
          newOrderDraft: false,
          orderHydration: { state: "available" },
          lines: [],
          promo: null,
          promoError: null,
          preparedLab: null,
          orderLabContext: isPreparedOrderLab(lab) ? { lab, orderReference: order.id } : null,
        });
      },
    }),
    {
      name: "agenteats-bag",
      storage: createJSONStorage(() => sessionStorage),
      partialize: (state) => ({
        lines: state.lines,
        address: state.address,
        promo: state.promo,
        newOrderDraft: state.newOrderDraft,
        checkoutAttempt: state.checkoutAttempt,
        preparedLab: state.preparedLab,
        orderLabContext: state.orderLabContext,
      }),
    },
  ),
);

export function cartCount(lines: CartLine[]) {
  return lines.reduce((n, l) => n + l.qty, 0);
}

export function cartSubtotal(lines: CartLine[]) {
  return lines.reduce((sum, l) => {
    const d = dishById(l.dishId);
    return sum + (d ? d.price * l.qty : 0);
  }, 0);
}

export function cartTotal(lines: CartLine[], promo: string | null = null) {
  const sub = cartSubtotal(lines);
  const off = discountFor(lines, promo);
  return Math.max(0, Math.round((sub - off) * 100) / 100);
}
