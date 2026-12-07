import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { BookOpen, ChevronDown, GraduationCap } from "lucide-react";
import { useGuides } from "@/lib/workshop/use-guides";
import type { WeekId } from "@/lib/workshop/week";

const ITEM =
  "flex min-h-11 cursor-pointer items-center gap-2 rounded-lg px-3 text-sm font-semibold text-ink outline-none data-[highlighted]:bg-tile";

/** The lab's two guides in one title-row menu: Lab 101, the lay of the land, and How it works, the
 * skill on this lab's own incident. Just after Lab 101 closes, the menu says for a few seconds that
 * it is still here. */
export function LabGuideMenu({ id, onPrimer }: { id: WeekId; onPrimer: () => void }) {
  const beacon = useGuides((state) => state.beacon);
  return (
    <span className="relative">
      <DropdownMenu.Root>
        <DropdownMenu.Trigger
          data-guide-menu
          className="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-pill px-2 text-sm font-semibold text-ink hover:text-ink-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          <BookOpen size={16} aria-hidden="true" />
          Guide
          <ChevronDown size={14} aria-hidden="true" />
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content
            align="end"
            sideOffset={6}
            className="z-50 min-w-56 rounded-xl bg-raised p-1.5 shadow-lift ring-1 ring-line"
          >
            <DropdownMenu.Item
              data-lab101-open
              className={ITEM}
              onSelect={() => useGuides.getState().openLab101()}
            >
              <GraduationCap size={16} aria-hidden="true" />
              Lab 101
            </DropdownMenu.Item>
            <DropdownMenu.Item data-lab-primer-toggle={id} className={ITEM} onSelect={onPrimer}>
              <BookOpen size={16} aria-hidden="true" />
              How it works
            </DropdownMenu.Item>
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      {beacon ? (
        <span
          role="status"
          className="lab101-beacon absolute left-1/2 top-full z-10 mt-2.5 w-max max-w-60 -translate-x-1/2 rounded-md bg-inverse px-3 py-2 text-sm font-medium text-inverse-ink shadow-lift"
        >
          <span
            aria-hidden="true"
            className="absolute -top-1 left-1/2 size-2 -translate-x-1/2 rotate-45 bg-inverse"
          />
          I&apos;m here if you need me again.
        </span>
      ) : null}
    </span>
  );
}
