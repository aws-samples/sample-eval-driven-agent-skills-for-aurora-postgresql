import { useState } from "react";
import type { HelpTopic } from "@/lib/workshop/step-help";
import { LINK } from "./control-styles";
import { LabCommand } from "./lab-flow";
import { Segmented } from "./request-waterfall";

/** Help beside a step, one topic at a time: what is new, how to use it at work, and what is real
 * or staged. It asks nothing and holds nothing. */
export function StepHelp({ topics }: { topics: readonly HelpTopic[] }) {
  const [shown, setShown] = useState(topics[0].id);
  const topic = topics.find(({ id }) => id === shown)!;
  return (
    <div data-step-help={shown} className="rounded-card bg-tile p-4">
      <div className="relative max-w-full overflow-x-auto">
        <Segmented
          label="Help with this step"
          options={topics.map(
            ({ id, name }) =>
              [
                id,
                <span key={id} className="whitespace-nowrap">
                  {name}
                </span>,
              ] as const,
          )}
          value={shown}
          onChange={setShown}
          flush
        />
      </div>
      {topic.command ? (
        <>
          <p className="mt-3 text-sm">{topic.command.about}</p>
          <div className="[&>div]:mt-2 [&>div]:bg-raised">
            <LabCommand command={topic.command.text} label={topic.command.copy} />
          </div>
        </>
      ) : null}
      <dl className="mt-3 text-sm">
        {topic.points.map(([title, text]) => (
          <div key={title} className="border-t border-line py-2">
            <dt className="font-semibold">{title}</dt>
            <dd className="text-ink-2">{text}</dd>
          </div>
        ))}
      </dl>
      {topic.source ? (
        <a href={topic.source.url} target="_blank" rel="noreferrer" className={LINK}>
          {topic.source.name}
        </a>
      ) : null}
    </div>
  );
}
