import { useState } from "react";
import { useNavigate } from "@tanstack/react-router";
import { RotateCcw } from "lucide-react";
import { useCart } from "@/lib/cart";
import { useMenu } from "@/lib/menu";

export function StartNewOrder() {
  const [confirm, setConfirm] = useState(false);
  const lines = useCart((state) => state.lines);
  const startNewOrder = useCart((state) => state.startNewOrder);
  const navigate = useNavigate();
  const reset = () => {
    startNewOrder();
    useMenu.setState({ query: "", filter: "popular" });
    setConfirm(false);
    void navigate({ to: "/" });
  };
  return (
    <div>
      <button
        type="button"
        onClick={() => (lines.length ? setConfirm(true) : reset())}
        className="inline-flex min-h-11 items-center gap-2 rounded-pill bg-tile px-4 text-sm font-medium text-ink transition-colors duration-150 hover:bg-line"
      >
        <RotateCcw className="size-4" aria-hidden />
        Start new order
      </button>
      {confirm && (
        <div
          className="mt-3 max-w-sm rounded-card bg-tile p-4"
          role="group"
          aria-label="Start a fresh bag"
        >
          <p className="text-sm text-ink">
            Empty this bag and start again? Placed orders stay saved.
          </p>
          <div className="mt-3 flex flex-wrap gap-3">
            <button
              type="button"
              onClick={reset}
              className="min-h-11 rounded-pill bg-ink px-4 text-sm font-medium text-canvas"
            >
              Empty bag and start again
            </button>
            <button
              type="button"
              onClick={() => setConfirm(false)}
              className="min-h-11 rounded-pill px-3 text-sm font-medium text-ink hover:bg-line"
            >
              Keep bag
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
