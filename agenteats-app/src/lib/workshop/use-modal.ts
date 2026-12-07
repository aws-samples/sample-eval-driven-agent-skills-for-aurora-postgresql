import { useEffect, type RefObject } from "react";

/** Shows `dialog` as a modal while `open`, and closes it otherwise. Escape closes it too; its
 * `onClose` handler tells the page, which then sets `open` false. */
export function useModal(dialog: RefObject<HTMLDialogElement | null>, open: boolean) {
  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    if (open && !node.open) node.showModal();
    if (!open && node.open) node.close();
  }, [dialog, open]);
}
