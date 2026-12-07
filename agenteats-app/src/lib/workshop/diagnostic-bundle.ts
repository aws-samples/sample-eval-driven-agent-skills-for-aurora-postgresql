import { DIAGNOSTICS, statementAt, type ShownTopic } from "./diagnostic-sql";
import { LAB_FOLDER, type WeekId } from "./week";

/** Each lab's `inspect.sql`, bundled at build time, by its folder under `labs/`. */
const INSPECTIONS: Partial<Record<string, string>> = Object.fromEntries(
  Object.entries(
    import.meta.glob<string>("../../../../labs/*/inspect.sql", {
      eager: true,
      query: "?raw",
      import: "default",
    }),
  ).flatMap(([path, text]) => {
    const folder = /labs\/([^/]+)\/inspect\.sql$/.exec(path)?.[1];
    return folder ? [[folder, text]] : [];
  }),
);

/** The lab's queries as its `inspect.sql` holds them now, each with the line it starts on. */
export function diagnosticTopics(lab: WeekId): ShownTopic[] {
  const file = INSPECTIONS[LAB_FOLDER[lab]] ?? "";
  return DIAGNOSTICS[lab].topics.flatMap((topic) => {
    const statement = statementAt(file, topic.starts);
    return statement ? [{ topic, statement }] : [];
  });
}

/** Everything the reference's find box searches in this card. */
export function diagnosticText(lab: WeekId): string[] {
  return [
    DIAGNOSTICS[lab].question,
    ...diagnosticTopics(lab).flatMap(({ topic, statement }) => [
      topic.name,
      statement.sql,
      topic.reading,
      topic.shortcut ? `:${topic.shortcut}` : "",
    ]),
  ];
}
