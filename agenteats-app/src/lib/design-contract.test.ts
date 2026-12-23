/* The design system's contract, checked against the source.
 *
 * Each colour means one thing: orange is an action, green proven, yellow a warning, red a
 * failure, and grey claims nothing. The old visual world's tokens are gone, type sits on six
 * sizes, and one focus colour rings every control. None of that fails a typecheck, so this
 * file reads every class string, colour variable and colour literal the app ships, and
 * `styles.css`, and fails on the first one that breaks it.
 *
 * Limits. The checks are lexical: they read what the source writes, not what renders.
 * - A class is followed through string literals, template parts and string constants in the
 *   same file or `control-styles.ts`. A class looked up at run time, such as `MAP[key]`, is not
 *   read; a state class can still come only from status-tone, because rule "names a state
 *   colour only in status-tone" forbids its spelling anywhere else, and no class may be built
 *   by interpolating its colour (`text-${x}`).
 * - A label is read where the source spells it: JSX text and literal branches. A label that
 *   is data, such as `{labels[outcome]}`, inside an action-coloured control, or in an
 *   action-coloured wrapper around one such as a stepper, fails unless it is listed in
 *   `DATA_LABELS` by file, enclosing component and expression, which names data that is never
 *   a state. Adding to that list is a claim a reviewer should check, and an entry the source
 *   no longer shows fails, so a stale entry authorizes nothing.
 * - A component is the nearest named function around an element; data shown in an anonymous
 *   callback belongs to the component that holds it.
 * - A component used inside a control, such as `<Grade>` inside a button, is checked where it
 *   is defined, not where it is used.
 * - Action-coloured text inside a control counts as part of that control's label, so rule
 *   "keeps the action colour on actions…" passes it. A known state word there still fails rule
 *   "never styles a state label with the action colour"; other orange text inside a control
 *   passes.
 * - Inline styles are read only as literals: a colour variable or hex value written in one
 *   fails; a colour computed at run time does not.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import ts from "typescript";

import { LABEL_TONE, labelKey } from "./status-tone.ts";

const SRC = join(import.meta.dirname, "..");
const STYLES = readFileSync(join(SRC, "styles.css"), "utf8");
const CSS = STYLES.replace(/\/\*[\s\S]*?\*\//g, "");
const TONE_MODULE = "lib/status-tone.ts";

const RETIRED = [
  "fresh",
  "fresh-ink",
  "fresh-soft",
  "alert",
  "bloom",
  "void",
  "paper",
  "card",
  "ticket",
  "heat",
  "water",
  "water-deep",
  "borough",
  "park",
  "grid",
  "rail",
  "forest",
  "forest-deep",
  "forest-line",
  "forest-ink",
];

/* Utilities whose value is a colour. `shadow` and `rounded` are left out on purpose: their
 * `card` is the shadow and radius token, not the retired colour. */
const COLOUR_UTILITY =
  "(?:bg|text|border(?:-[trblxy])?|ring(?:-offset)?|outline|fill|stroke|divide|decoration|caret|from|via|to)";
const RETIRED_UTILITY = new RegExp(
  `(?<![\\w-])${COLOUR_UTILITY}-(?:${RETIRED.join("|")})(?:/\\d+)?(?![\\w-])`,
);
const RETIRED_PROPERTY = new RegExp(`--color-(?:${RETIRED.join("|")})(?![\\w-])`);

const STATE_CLASS =
  /^(?:bg|text|border(?:-[trblxy])?|ring|outline|decoration|fill|stroke|divide)-(?:proven|warn|fail)(?:-soft)?(?:\/\d+)?$|^(?:text|bg)-on-fail$/;
/* A state or action colour variable, which only status-tone (states) or styles.css may name. */
const MEANING_PROPERTY = /--color-(?:proven|warn|fail|on-fail|accent|on-accent)\b/;
/* A literal that ends in a colour utility's prefix builds a class by interpolation. */
const COLOUR_HEAD =
  /(?:^|[\s:])-?(?:bg|text|border(?:-[trblxy])?|ring|outline|fill|stroke|divide|decoration|caret)-$/;
/* A raw colour value. Only the basemap palette and the theme's browser-chrome canvas, which
 * cannot read a CSS variable, may write one; both are held to styles.css by their tests. */
const RAW_COLOUR = /#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|oklch|oklab)\(/i;
const RAW_COLOUR_FILES = new Set(["lib/map/palette.ts", "lib/theme.ts"]);
/* In styles.css, the action colour belongs to these rules, and the state colours to the map's
 * own markers (`.ae-persona*` and `.ae-marker*`); every other surface gets them through
 * status-tone's classes. */
/* The spotlight tour's ring and its ping mark the one control the tour asks the participant to
 * act on, so they take the action colour. `LiveDot` and the wait bar take it muted toward grey:
 * something running, never a filled action. */
const ACTION_SELECTORS = new Set([
  "::selection",
  "input, textarea",
  ".spot-ring",
  ".spot-ping",
  ".live-dot, .live-fill",
]);
/* Data an action-coloured control may show as its label: names, titles, counts and file
 * labels, never a state. Each entry is `file component: expression`. See the header's limits. */
const DATA_LABELS = new Set<string>([
  // the order note's link to the lab: Open or Back to Incident Lab, by first visit
  "components/site/order-notice.tsx OrderNotice: linkText",
  // a step's number in its marker
  "components/ops/lab-stepper.tsx LabStepper: step.number",
  // the hub's next lab (Start or Continue) and the other labs: lab titles
  "components/ops/week-hub.tsx NextLab: handOffLabel(next.verb, title)",
  "components/ops/week-hub.tsx LabRow: title",
  // the reference's link back to the lab, by the lab's title
  "components/ops/week-support.tsx WeekReference: title",
  // the reference's jump links, each a card's fixed name
  "components/ops/week-support.tsx WeekReference: label",
  // the documentation page a step's help rests on, by its title
  "components/ops/step-help.tsx StepHelp: topic.source.name",
  // a diagnostic query's documentation page title
  "components/ops/diagnostic-sql.tsx DiagnosticSql: current.topic.doc.title",
  "components/ops/week-support.tsx WeekReference: DAY[other]",
  // the next lab's day, and the lab's own title on Finish while it is the current action
  "components/ops/task-return.tsx FinishLab: DAY[next]",
  "components/ops/task-return.tsx FinishLab: title",
  // the next lab's day on Key takeaways' Continue link
  "components/ops/key-takeaways.tsx KeyTakeaways: DAY[next]",
  // the Do next bar's one label: a card's button, Go to a card, Reset or Next: a task
  "components/ops/do-next-bar.tsx DoNextBar: label",
  // a tour stop's own button, which presses the ringed target: a fixed action label
  "components/ops/spotlight.tsx Spotlight: stop.cta",
  // the AWS console links' words, passed to the one shared pill (the popover's three fixed view
  // titles, Open trace in CloudWatch, Open the PostgreSQL log group): a link, or the inert
  // button it is before the console sign-in tick
  "components/ops/console-link.tsx ConsoleLink: children",
  // a card's own button label, filled while it is the current action
  "components/ops/relay-action.tsx RelayAction: card.button",
  // a practice case's name on the link that opens its record
  "components/ops/recovery-split.tsx RequirementList: item.case",
  "components/ops/eval-forms.tsx GradeAnswersForm: card.button",
  "components/ops/eval-forms.tsx FreezeForm: card.button",
  // Write skill: the step card's Add this step while it is the current action, and the part of a
  // help hint that names a runbook heading
  "components/ops/skill-fill-card.tsx StepFill: card.button",
  // Prove recovery: the TODO card's Add to evaluator.py while it is the current action
  "components/ops/recovery-fill-card.tsx TodoFill: card.button",
  // Evaluate: the task a held Run live comparison links to ("Go to 2 Write skill")
  "components/ops/live-comparison-controls.tsx LiveComparisonControls: STEP_NAME[to]",
  "components/ops/todo-help.tsx HintText: part.text",
  // a loader's fixed label (Use my SKILL.md, Load my latest receipt), filled while its card is
  // the current action
  "components/ops/workspace-loader.tsx WorkspaceLoader: LOAD_BUTTON[kind]",
  // a confirmation's button, filled
  "components/ops/confirm-panel.tsx ConfirmPanel: button",
  // Fast track's sheet: Fast track Friday or Fast track Sunday, the day of a lab
  "components/ops/fast-track.tsx FastTrackSheet: FAST_TRACK_DAY[lab]",
  // Reset's sheet: Reset the run, or Start Midweek over (each lab its own), fixed action labels
  "components/ops/lab-reset.tsx LabResetSheet: resetButton(lab, choice)",
  "components/ops/customer-incident.tsx CustomerIncidentControls: step.button",
  "components/ops/customer-incident.tsx CustomerIncidentControls: BUSY[step.action]",
  // how many of a dish are in the bag, on its page's stepper
  "components/site/bag-control.tsx BagControl: qty",
  // Place order, its pending copy and elapsed seconds
  "components/site/live-checkout.tsx LiveCheckoutButton: label",
  "components/site/live-checkout.tsx LiveCheckoutButton: pendingLabel(elapsed)",
  "components/site/live-checkout.tsx LiveCheckoutButton: (elapsed / 1000).toFixed(1)",
  // the promo code
  "routes/_shop/cart.tsx PromoField: FEATURED_PROMO.code",
  "routes/_shop/dish/$id.tsx DishPage: FEATURED_PROMO.code",
  // the dish count, and the words the empty search suggests
  "routes/_shop/index.tsx Menu: DISHES.length",
  "routes/_shop/index.tsx Suggestions: word",
]);
/* The Incident Lab's files, whose filled controls come only from the shared PRIMARY style, so
 * the journey can hold each view to one of them. */
const LAB_FILES = /^(components\/ops\/|routes\/lab)/;
const ACTION_CLASS =
  /^-?(?:bg|text|border(?:-[trblxy])?|ring|outline|decoration|fill|stroke|divide|caret)-(?:accent|accent-strong|accent-ink|on-accent)(?:\/\d+)?$/;
const TONE_NAMES = new Set(["TONE", "toneText", "toneOf", "toolStatusTone", "customerTone"]);
const INTERACTIVE = new Set(["a", "button", "summary", "select", "input", "textarea", "label"]);
const WORDMARK = "AgentEats";
/* On Skills, the pen and the words "You write" beside the sections a participant writes wear the
 * action colour, as decision 9 of the overhaul plan records. Each entry is `file component`, and
 * only that pen and that copy qualify. In What your skill changed, the same pen marks the part of
 * SKILL.md (or the rubric line) a check reads that the participant wrote. Write skill's panel tags
 * each step and part to write "Guided exercise" in a tinted outline, never a fill. */
const AUTHORING_MARKS = new Set([
  "components/ops/week-support.tsx SkillSections",
  "components/ops/skill-live.tsx YoursRow",
  "components/ops/skill-live.tsx ExerciseTag",
  "components/ops/skill-comparison.tsx CheckOrigin",
]);
const authoringMark = (file: string, element: Element) =>
  AUTHORING_MARKS.has(`${file} ${element.component}`) &&
  (element.tag === "PenLine" ||
    element.copy === "You write" ||
    element.copy === "You write this" ||
    element.copy === "Guided exercise");
/* Something running now is marked by `LiveDot` alone: one muted orange dot whose colour lives in
 * `.live-dot`, so it is never a filled action (23 October 2026). Only the run's state pill and the
 * order notice pulse, in their state's colour. */
const LIVE_DOT_FILE = "components/live-dot.tsx";
const PULSING_STATE_DOTS = new Set([
  "components/ops/run-clock.tsx",
  "components/ops/order-toast.tsx",
]);
/* The workshop steps' own label wears the brand colour too: it names who is speaking, as the
 * wordmark does. Only that one label, in that one file. */
const WORKSHOP_LABEL = { file: "components/site/workshop-strip.tsx", copy: "Workshop" };

const TYPE_SCALE = new Set(["xs", "sm", "base", "xl", "2xl", "4xl"]);
/* 56 and 64 px belong to one element: the storefront hero's heading. */
const HERO_SCALE = new Set(["5xl", "6xl"]);
const HERO_FILE = "routes/_shop/index.tsx";
const HERO_TAG = "h1";
const SIZE_NAME = /^text-(micro|2xs|xs|sm|base|md|lg|xl|[2-9]xl)$/;
const SCALE_PX = [12, 14, 16, 20, 28, 44, 56, 64];

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) return sources(path);
    const shipped = /\.tsx?$/.test(entry) && !/\.test\.ts$/.test(entry);
    return shipped && entry !== "routeTree.gen.ts" ? [path] : [];
  });
}

type Source = { file: string; tree: ts.SourceFile; literals: string[] };

const SOURCES: Source[] = sources(SRC).map((path) => {
  const text = readFileSync(path, "utf8");
  const kind = path.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const tree = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true, kind);
  return { file: relative(SRC, path), tree, literals: literalsOf(tree) };
});

/** Every string the file ships, without its comments: literals and template parts. A
 * property's own name, such as a MapLibre paint key, is not a string it ships. */
function literalsOf(node: ts.Node): string[] {
  const found: string[] = [];
  const visit = (child: ts.Node) => {
    if (child.parent && ts.isPropertyAssignment(child.parent) && child.parent.name === child)
      return;
    if (child.parent && ts.isLiteralTypeNode(child.parent)) return;
    if (
      ts.isStringLiteral(child) ||
      ts.isNoSubstitutionTemplateLiteral(child) ||
      ts.isTemplateHead(child) ||
      ts.isTemplateMiddle(child) ||
      ts.isTemplateTail(child)
    )
      found.push(child.text);
    ts.forEachChild(child, visit);
  };
  visit(node);
  return found;
}

/** A class token without its variants: `hover:bg-tile` is `bg-tile`. */
function base(token: string): string {
  return token.slice(token.lastIndexOf(":") + 1);
}

function tokens(strings: string[]): string[] {
  return strings.flatMap((value) => value.split(/\s+/)).filter(Boolean);
}

function offenders(test: (source: Source) => string[]): string[] {
  return SOURCES.flatMap((source) => test(source).map((what) => `${source.file}: ${what}`));
}

/** String constants a className can name, per file, plus the shared control styles. */
function constants(tree: ts.SourceFile): Map<string, string> {
  const map = new Map<string, string>();
  tree.forEachChild((statement) => {
    if (!ts.isVariableStatement(statement)) return;
    for (const declaration of statement.declarationList.declarations) {
      const init = declaration.initializer;
      if (ts.isIdentifier(declaration.name) && init && ts.isStringLiteralLike(init))
        map.set(declaration.name.text, init.text);
    }
  });
  return map;
}

const SHARED = constants(
  SOURCES.find((source) => source.file === "components/ops/control-styles.ts")!.tree,
);

type Element = {
  tag: string;
  component: string;
  classes: string[];
  toned: boolean;
  words: string[];
  copy: string;
  data: string[];
  inside: boolean;
  contains: boolean;
  line: number;
};

function tagOf(node: ts.JsxElement | ts.JsxSelfClosingElement): string {
  return (ts.isJsxElement(node) ? node.openingElement : node).tagName.getText();
}

function interactive(tag: string): boolean {
  return INTERACTIVE.has(tag) || tag === "Link" || tag.endsWith("Link");
}

/** The classes a className expression can produce, and whether it asks status-tone. */
function classesOf(expression: ts.Node, local: Map<string, string>) {
  const strings: string[] = [];
  let toned = false;
  const visit = (node: ts.Node) => {
    if (ts.isStringLiteralLike(node) || ts.isTemplateLiteralToken(node)) strings.push(node.text);
    else if (ts.isIdentifier(node)) {
      if (TONE_NAMES.has(node.text)) toned = true;
      const value = local.get(node.text) ?? SHARED.get(node.text);
      if (value !== undefined) strings.push(value);
    }
    ts.forEachChild(node, visit);
  };
  visit(expression);
  return { classes: tokens(strings), toned };
}

/** What an element says when its source spells it out: `copy` is its written text, and
 * `words` each whole alternative it can show, such as the branches of `{ok ? "PASS" : "FAIL"}`.
 * A word inside a sentence is not a label, so fragments of copy are never words. */
function textOf(node: ts.Node): { words: string[]; copy: string } {
  const words: string[] = [];
  const copy: string[] = [];
  const visit = (child: ts.Node) => {
    if (ts.isJsxAttributes(child)) return;
    if (ts.isJsxText(child) && child.text.trim()) copy.push(child.text.trim());
    else if (
      ts.isStringLiteralLike(child) &&
      (ts.isJsxExpression(child.parent) ||
        (ts.isConditionalExpression(child.parent) && child.parent.condition !== child))
    )
      words.push(child.text);
    ts.forEachChild(child, visit);
  };
  ts.forEachChild(node, visit);
  const written = copy.join(" ");
  return { words: written ? [...words, written] : words, copy: written };
}

/** The expressions an element shows that are data rather than written words. A literal, an
 * element, and a conditional or fallback between them are words; a template's text is words
 * and its holes are data; anything else, such as `labels[outcome]`, is data. */
function dataOf(node: ts.Node): string[] {
  const found: string[] = [];
  const shown = (expression: ts.Expression): void => {
    if (ts.isParenthesizedExpression(expression)) return shown(expression.expression);
    if (ts.isConditionalExpression(expression)) {
      shown(expression.whenTrue);
      shown(expression.whenFalse);
      return;
    }
    if (ts.isBinaryExpression(expression)) {
      const operator = expression.operatorToken.kind;
      if (operator === ts.SyntaxKind.AmpersandAmpersandToken) return shown(expression.right);
      if (
        operator === ts.SyntaxKind.QuestionQuestionToken ||
        operator === ts.SyntaxKind.BarBarToken
      ) {
        shown(expression.left);
        shown(expression.right);
        return;
      }
    }
    if (ts.isTemplateExpression(expression)) {
      for (const span of expression.templateSpans) shown(span.expression);
      return;
    }
    const word =
      ts.isStringLiteralLike(expression) ||
      ts.isNumericLiteral(expression) ||
      ts.isJsxElement(expression) ||
      ts.isJsxSelfClosingElement(expression) ||
      ts.isJsxFragment(expression) ||
      expression.kind === ts.SyntaxKind.NullKeyword;
    if (!word) found.push(expression.getText());
  };
  const visit = (child: ts.Node) => {
    if (ts.isJsxAttributes(child)) return;
    if (ts.isJsxExpression(child) && child.expression) shown(child.expression);
    ts.forEachChild(child, visit);
  };
  ts.forEachChild(node, visit);
  return found;
}

function containsInteractive(node: ts.Node): boolean {
  let found = false;
  const visit = (child: ts.Node) => {
    if ((ts.isJsxElement(child) || ts.isJsxSelfClosingElement(child)) && interactive(tagOf(child)))
      found = true;
    if (!found) ts.forEachChild(child, visit);
  };
  ts.forEachChild(node, visit);
  return found;
}

/** The nearest named function around a node: a function declaration, or a function or arrow
 * assigned to a name. Anonymous callbacks, such as a `.map` body, belong to their holder. */
function componentOf(node: ts.Node): string {
  for (let at: ts.Node | undefined = node.parent; at; at = at.parent) {
    if (ts.isFunctionDeclaration(at) && at.name) return at.name.text;
    if (
      (ts.isArrowFunction(at) || ts.isFunctionExpression(at)) &&
      ts.isVariableDeclaration(at.parent) &&
      ts.isIdentifier(at.parent.name)
    )
      return at.parent.name.text;
  }
  return "(module)";
}

/** Every JSX element with a className, with what it is inside and what it contains. */
function elements(source: Source): Element[] {
  const local = constants(source.tree);
  const found: Element[] = [];
  const walk = (node: ts.Node, inside: boolean) => {
    if (ts.isJsxElement(node) || ts.isJsxSelfClosingElement(node)) {
      const tag = tagOf(node);
      const opening = ts.isJsxElement(node) ? node.openingElement : node;
      const attribute = opening.attributes.properties.find(
        (property) => ts.isJsxAttribute(property) && property.name.getText() === "className",
      ) as ts.JsxAttribute | undefined;
      if (attribute?.initializer) {
        const { classes, toned } = classesOf(attribute.initializer, local);
        found.push({
          tag,
          component: componentOf(node),
          classes,
          toned,
          ...textOf(node),
          data: dataOf(node),
          inside,
          contains: containsInteractive(node),
          line: source.tree.getLineAndCharacterOfPosition(node.getStart()).line + 1,
        });
      }
      ts.forEachChild(node, (child) => walk(child, inside || interactive(tag)));
      return;
    }
    ts.forEachChild(node, (child) => walk(child, inside));
  };
  walk(source.tree, false);
  return found;
}

const ELEMENTS = SOURCES.map((source) => ({ source, elements: elements(source) }));

function elementOffenders(test: (element: Element, file: string) => string | null): string[] {
  return ELEMENTS.flatMap(({ source, elements }) =>
    elements.flatMap((element) => {
      const problem = test(element, source.file);
      return problem ? [`${source.file}:${element.line} <${element.tag}> ${problem}`] : [];
    }),
  );
}

/** A class the element wears itself, not one an arbitrary variant such as `[&_a]:` hands to
 * its descendants. */
const own = (element: Element) => element.classes.filter((token) => !token.includes("[&"));
const isState = (element: Element) =>
  element.toned || own(element).some((token) => STATE_CLASS.test(base(token)));
const isAction = (element: Element) => own(element).some((token) => ACTION_CLASS.test(base(token)));
/** An action-coloured control, something inside one, or a wrapper around controls: whatever
 * it shows is read in the action colour. */
const showsActionData = (element: Element) =>
  isAction(element) && (interactive(element.tag) || element.inside || element.contains);

/** Each data expression an action-coloured control or wrapper shows, keyed as `DATA_LABELS`
 * keys it, with where it is. */
const ACTION_DATA = ELEMENTS.flatMap(({ source, elements }) =>
  elements.flatMap((element) =>
    showsActionData(element)
      ? element.data.map((expression) => ({
          key: `${source.file} ${element.component}: ${expression}`,
          where: `${source.file}:${element.line} <${element.tag}> ${element.component}: ${expression}`,
        }))
      : [],
  ),
);

/* A raw colour in a stylesheet rule. Only the two token blocks define colours; a rule may
 * darken a shadow with black at an opacity, and nothing else. */
const RULE_RAW_COLOUR = /#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|oklch|oklab|lab|lch|hwb)\([^)]*\)/gi;
const SHADOW_BLACK = /^rgb\(0 0 0 \/ \d+%\)$/;
const TOKEN_BLOCKS = new Set(["@theme", ':root[data-theme="dark"]']);

describe("colour tokens", () => {
  it("names none of the retired tokens", () => {
    const found = offenders(({ literals }) =>
      literals.filter((value) => RETIRED_UTILITY.test(value) || RETIRED_PROPERTY.test(value)),
    );
    assert.deepEqual(found, []);
    assert.doesNotMatch(CSS, RETIRED_PROPERTY, "styles.css defines or reads a retired token");
  });

  it("names only colour tokens styles.css defines", () => {
    const defined = new Set([...CSS.matchAll(/--color-([\w-]+):/g)].map((match) => match[1]));
    const keyword = /^(transparent|current|inherit)$/;
    // Also a gradient's direction (`bg-linear-to-t`) and a colour stop's position (`from-70%`).
    const notColour =
      /^(\d+|\d+%|linear-to-(?:[tblr]|[tb][lr])|[xytblr]|[xy]-\d+|offset-\d+|none|hidden|solid|dashed|dotted|double|collapse|separate|inset|left|center|right|justify|start|end|wrap|nowrap|balance|pretty|ellipsis|clip|cover|contain|no-repeat|fixed|micro|2xs|xs|sm|base|md|lg|xl|[2-9]xl)$/;
    const utility = new RegExp(`^-?${COLOUR_UTILITY}-(.+?)(?:/\\d+)?$`);
    const found = offenders(({ literals }) =>
      tokens(literals).flatMap((token) => {
        const name = base(token).match(utility)?.[1];
        if (!name || name.startsWith("[") || keyword.test(name) || notColour.test(name)) return [];
        return defined.has(name) ? [] : [token];
      }),
    );
    assert.deepEqual(found, []);
  });

  it("reads every colour token it defines, and defines every one it reads", () => {
    const defined = new Set([...CSS.matchAll(/--color-([\w-]+):/g)].map((match) => match[1]));
    const literals = SOURCES.flatMap((source) => source.literals);
    const utility = new RegExp(`^-?${COLOUR_UTILITY}-(.+?)(?:/\\d+)?$`);
    const variables = [
      ...[...CSS.matchAll(/var\(--color-([\w-]+)\)/g)].map((match) => match[1]),
      ...literals.flatMap((value) => [...value.matchAll(/--color-([\w-]+)/g)].map((m) => m[1])),
    ];
    const read = new Set([
      ...tokens(literals).flatMap((token) => base(token).match(utility)?.[1] ?? []),
      ...variables,
    ]);
    assert.deepEqual(
      [...defined].filter((name) => !read.has(name)),
      [],
      "defined in styles.css and read by nothing",
    );
    assert.deepEqual(
      variables.filter((name) => !defined.has(name)),
      [],
      "read as a variable and never defined",
    );
  });

  it("uses no arbitrary colour or size", () => {
    const arbitrary = new RegExp(`^-?${COLOUR_UTILITY}-\\[`);
    const found = offenders(({ literals }) =>
      tokens(literals).filter((token) => arbitrary.test(base(token))),
    );
    assert.deepEqual(found, []);
  });
});

describe("colour meaning", () => {
  it("names a state colour only in status-tone", () => {
    const found = offenders(({ file, literals }) =>
      file === TONE_MODULE
        ? literals.filter((value) => /--color-(?:accent|on-accent)\b/.test(value))
        : [
            ...tokens(literals).filter((token) => STATE_CLASS.test(base(token))),
            ...literals.filter((value) => MEANING_PROPERTY.test(value)),
          ],
    );
    assert.deepEqual(found, []);
  });

  it("names a terminal colour only in status-tone", () => {
    const terminal = /^(?:bg|text|border(?:-[trblxy])?|ring|outline|decoration|fill|stroke)-term-/;
    const found = offenders(({ file, literals }) =>
      file === TONE_MODULE ? [] : tokens(literals).filter((token) => terminal.test(base(token))),
    );
    assert.deepEqual(found, []);
    const defined = [...CSS.matchAll(/--color-(term-[\w-]+):\s*(#[0-9a-f]{6});/g)].map(
      ([, name, value]) => `${name} ${value}`,
    );
    assert.deepEqual(defined, [
      "term-prompt #30d158",
      "term-section #ff7a2e",
      "term-fail #ff6961",
      "term-file #64a8ff",
      "term-policy #f3c300",
    ]);
  });

  it("builds no colour class by interpolation and writes no raw colour", () => {
    const found = offenders(({ file, literals }) => [
      ...literals.filter((value) => COLOUR_HEAD.test(value)).map((value) => `"${value}"`),
      ...(RAW_COLOUR_FILES.has(file) ? [] : literals.filter((value) => RAW_COLOUR.test(value))),
    ]);
    assert.deepEqual(found, []);
  });

  it("keeps the action colour and the state colours to their own rules in styles.css", () => {
    const found: string[] = [];
    for (const [, rawSelector, body] of CSS.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      const selector = rawSelector.trim().replace(/\s+/g, " ").replace(/ ,/g, ",");
      for (const [, name] of body.matchAll(/var\(--color-([\w-]+)\)/g)) {
        const action = /^(?:accent|on-accent)/.test(name);
        const state = /^(?:proven|warn|fail|on-fail)/.test(name);
        if (action && !ACTION_SELECTORS.has(selector)) found.push(`${selector}: ${name}`);
        const marker = (part: string) => /^\.ae-(?:persona|marker)\b/.test(part.trim());
        if (state && !selector.split(",").every(marker)) found.push(`${selector}: ${name}`);
      }
    }
    assert.deepEqual(found, []);
  });

  it("writes no raw colour in a styles.css rule outside the token blocks", () => {
    const found: string[] = [];
    for (const [, rawSelector, body] of CSS.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      // A statement at-rule before a block, such as @import, is not part of its selector.
      const selector = rawSelector.split(";").at(-1)!.trim().replace(/\s+/g, " ");
      if (TOKEN_BLOCKS.has(selector)) continue;
      for (const [colour] of body.matchAll(RULE_RAW_COLOUR))
        if (!SHADOW_BLACK.test(colour)) found.push(`${selector}: ${colour}`);
    }
    assert.deepEqual(found, []);
  });

  it("never styles an action with a state colour", () => {
    const found = elementOffenders((element) =>
      interactive(element.tag) && isState(element) ? "is an action in a state colour" : null,
    );
    assert.deepEqual(found, []);
  });

  it("never styles a state label with the action colour", () => {
    const found = elementOffenders((element) => {
      if (!isAction(element)) return null;
      const label = element.words.find((word) => labelKey(word) in LABEL_TONE);
      return label ? `shows "${label}" in the action colour` : null;
    });
    assert.deepEqual(found, []);
  });

  it("shows no data as a label in the action colour unless it is declared never a state", () => {
    const found = ACTION_DATA.filter(({ key }) => !DATA_LABELS.has(key)).map(({ where }) => where);
    assert.deepEqual(found, []);
  });

  it("declares only data labels an action-coloured control still shows", () => {
    const shown = new Set(ACTION_DATA.map(({ key }) => key));
    assert.deepEqual(
      [...DATA_LABELS].filter((key) => !shown.has(key)),
      [],
      "a DATA_LABELS entry no element matches",
    );
  });

  it("keeps the action colour on actions, their wrappers, the wordmark and the workshop label", () => {
    const found = ELEMENTS.flatMap(({ source, elements }) =>
      elements
        .filter(
          (element) =>
            isAction(element) &&
            !interactive(element.tag) &&
            !element.inside &&
            !element.contains &&
            element.copy !== WORDMARK &&
            !(source.file === WORKSHOP_LABEL.file && element.copy === WORKSHOP_LABEL.copy) &&
            !authoringMark(source.file, element),
        )
        .map(
          (element) =>
            `${source.file}:${element.line} <${element.tag}> uses the action colour but is not an action`,
        ),
    );
    assert.deepEqual(found, []);
  });

  it("allows the authoring mark only where it is declared, and every declaration is used", () => {
    const used = new Set(
      ELEMENTS.flatMap(({ source, elements }) =>
        elements
          .filter((element) => isAction(element) && authoringMark(source.file, element))
          .map((element) => `${source.file} ${element.component}`),
      ),
    );
    assert.deepEqual(
      [...AUTHORING_MARKS].filter((key) => !used.has(key)),
      [],
    );
  });

  it("allows the workshop label only while the strip still shows it", () => {
    const labels = ELEMENTS.filter(({ source }) => source.file === WORKSHOP_LABEL.file).flatMap(
      ({ elements }) =>
        elements.filter(
          (element) =>
            isAction(element) && !interactive(element.tag) && element.copy === WORKSHOP_LABEL.copy,
        ),
    );
    assert.ok(labels.length > 0, "WORKSHOP_LABEL matches no action-coloured label");
  });

  it("fills an Incident Lab control only through the shared PRIMARY style", () => {
    const found = offenders(({ file, literals }) =>
      LAB_FILES.test(file) && file !== "components/ops/control-styles.ts"
        ? tokens(literals).filter((token) => /^bg-accent(\/\d+)?$/.test(base(token)))
        : [],
    );
    assert.deepEqual(found, []);
    assert.match(SHARED.get("PRIMARY") ?? "", /(^|\s)bg-accent(\s|$)/);
  });

  it("marks something running only with LiveDot", () => {
    const found = offenders(({ file, literals }) =>
      tokens(literals).flatMap((token) => {
        if (base(token) === "live-dot" && file !== LIVE_DOT_FILE) return [`${file}: live-dot`];
        if (base(token) === "animate-ping" && !PULSING_STATE_DOTS.has(file))
          return [`${file}: animate-ping`];
        return [];
      }),
    );
    assert.deepEqual(found, []);
  });

  it("draws a filled action as a pill", () => {
    const found = elementOffenders((element) =>
      element.classes.some((token) => /^bg-accent(\/\d+)?$/.test(token)) &&
      !element.classes.includes("rounded-pill")
        ? "is a filled action without rounded-pill"
        : null,
    );
    assert.deepEqual(found, []);
  });

  it("rings every focused control in the focus colour", () => {
    const focusColour = /^(outline|ring)-(?!\d|offset|none|hidden|inset)([\w-]+?)(\/\d+)?$/;
    const found = offenders(({ literals }) =>
      tokens(literals).filter((token) => {
        if (!/(^|:)[^:]*focus[^:]*:/.test(token)) return false;
        const colour = base(token).match(focusColour)?.[2];
        return colour !== undefined && colour !== "focus";
      }),
    );
    assert.deepEqual(found, []);
    const focusRules = [...CSS.matchAll(/([^{}]*:focus[^{}]*)\{([^}]*)\}/g)];
    assert.ok(focusRules.length > 0, "styles.css styles focus");
    for (const [, selector, body] of focusRules)
      for (const colour of body.matchAll(/(?:outline|box-shadow)[^;]*var\(--color-([\w-]+)\)/g))
        assert.equal(colour[1], "focus", `${selector.trim()} rings in ${colour[1]}`);
  });
});

/* `@theme` defines the scale; stage mode (`:root[data-stage]`) moves sizes up it. */
const THEME_BLOCK = CSS.match(/@theme\s*\{([\s\S]*?)\n\}/)?.[1] ?? "";
const STAGE_BLOCK = CSS.match(/:root\[data-stage\]\s*\{([^}]*)\}/)?.[1] ?? "";
const textSizes = (block: string) =>
  [...block.matchAll(/--text-([\w]+):\s*([\d.]+)rem;/g)].map(([, name, rem]) => ({
    name,
    px: Number(rem) * 16,
  }));

describe("type", () => {
  it("keeps six sizes, and gives the hero's two to the storefront hero heading alone", () => {
    const sizes = textSizes(THEME_BLOCK);
    assert.deepEqual(
      sizes.map((size) => size.px),
      SCALE_PX,
      "styles.css defines exactly the scale",
    );
    assert.deepEqual(
      sizes.map((size) => size.name),
      [...TYPE_SCALE, ...HERO_SCALE],
    );
    assert.match(CSS, /--text-\*:\s*initial;/, "the default scale is cleared");
    const size = (token: string) => base(token).match(SIZE_NAME)?.[1];
    const hero = (token: string) => HERO_SCALE.has(size(token) ?? "");
    const found = offenders(({ literals }) =>
      tokens(literals).filter(
        (token) => size(token) && !TYPE_SCALE.has(size(token)!) && !hero(token),
      ),
    );
    assert.deepEqual(found, []);
    // Each hero size a file writes must be one the hero heading wears, and only it may wear one.
    const heading = ELEMENTS.find(({ source }) => source.file === HERO_FILE)!.elements.filter(
      (element) => element.tag === HERO_TAG && element.classes.some(hero),
    );
    assert.equal(heading.length, 1, `one <${HERO_TAG}> in ${HERO_FILE} wears the hero sizes`);
    const worn = heading[0].classes.filter(hero).length;
    const written = offenders(({ file, literals }) =>
      tokens(literals)
        .filter(hero)
        .map((token) => `${file}: ${token}`),
    );
    assert.deepEqual(
      written.filter((entry) => !entry.startsWith(`${HERO_FILE}: `)),
      [],
      "a hero size outside the storefront hero",
    );
    assert.equal(written.length, worn, "a hero size written outside the hero heading's class");
    const others = elementOffenders((element) =>
      element.classes.some(hero) && element !== heading[0] ? "wears a hero size" : null,
    );
    assert.deepEqual(others, []);
  });

  it("moves stage mode's sizes one step up the same scale, and leaves the display sizes alone", () => {
    const stage = textSizes(STAGE_BLOCK);
    assert.deepEqual(
      stage.map((size) => size.name),
      [...TYPE_SCALE].filter((name) => name !== "4xl"),
    );
    for (const { name, px } of stage) {
      const step = SCALE_PX.indexOf(textSizes(THEME_BLOCK).find((s) => s.name === name)!.px);
      assert.equal(px, SCALE_PX[step + 1], `stage --text-${name} is ${px}px`);
    }
  });

  it("sets every stylesheet and SVG size from the scale", () => {
    for (const [, value] of CSS.matchAll(/font-size:\s*([^;]+);/g))
      assert.match(value, /^var\(--text-(xs|sm|base|xl|2xl|4xl)\)$/, `font-size: ${value}`);
    const found = ELEMENTS.flatMap(({ source }) => {
      const sizes: string[] = [];
      const visit = (node: ts.Node) => {
        if (ts.isJsxAttribute(node) && node.name.getText() === "fontSize") {
          const value = node.initializer?.getText().replace(/["{}]/g, "") ?? "";
          if (!SCALE_PX.slice(0, 6).includes(Number(value)))
            sizes.push(`${source.file}: fontSize ${value}`);
        }
        ts.forEachChild(node, visit);
      };
      visit(source.tree);
      return sizes;
    });
    assert.deepEqual(found, []);
  });

  it("sets the basemap's place names on the scale, in their own case", () => {
    const basemap = SOURCES.find((source) => source.file === "components/ops/nyc-basemap.tsx")!;
    const sizes: number[] = [];
    let transformed = false;
    const visit = (node: ts.Node) => {
      if (ts.isPropertyAssignment(node) && ts.isStringLiteral(node.name)) {
        if (node.name.text === "text-transform") transformed = true;
        if (node.name.text === "text-size") {
          const value = node.initializer;
          // A zoom interpolation lists zoom and size in pairs after its three heads.
          if (ts.isArrayLiteralExpression(value))
            value.elements.slice(3).forEach((stop, index) => {
              if (index % 2 === 1) sizes.push(Number(stop.getText()));
            });
          else sizes.push(Number(value.getText()));
        }
      }
      ts.forEachChild(node, visit);
    };
    visit(basemap.tree);
    assert.ok(sizes.length > 0, "the basemap sizes its labels");
    for (const size of sizes)
      assert.ok(SCALE_PX.slice(0, 6).includes(size), `basemap label at ${size}px`);
    assert.equal(transformed, false, "the basemap's labels keep their own case");
  });

  it("uses no extra-bold weight and no uppercase tracked labels", () => {
    const retired =
      /^(font-extrabold|font-black|uppercase|tracking-wide|tracking-wider|tracking-widest)$/;
    const found = elementOffenders((element) => {
      const token = element.classes.find((value) => retired.test(base(value)));
      return token ? `carries ${token}` : null;
    });
    assert.deepEqual(found, []);
  });
});

describe("old visual world", () => {
  it("ships none of its CSS or markup", () => {
    assert.doesNotMatch(
      CSS,
      /\.(coupon|forest|stamp|ticket|pass-rail|dupe|keyline|punch|hanging-rail)\b|--ease-stamp|feTurbulence/,
    );
    const found = elementOffenders((element) =>
      element.classes.some((token) => /^(coupon|forest|stamp|ticket|pass-rail|dupe)/.test(token))
        ? "carries an old-world class"
        : null,
    );
    assert.deepEqual(found, []);
  });
});

/* Copy rule: the Incident Lab's on-screen text uses no middle dot. The storefront's rating, time
 * and fee separators follow the delivery-app convention and are not read. */
const DOT_FREE = /^(components\/ops\/|lib\/workshop\/)/;

function shownText(tree: ts.SourceFile): string[] {
  const found = literalsOf(tree);
  const visit = (node: ts.Node) => {
    if (ts.isJsxText(node)) found.push(node.text);
    ts.forEachChild(node, visit);
  };
  visit(tree);
  return found;
}

describe("copy rule", () => {
  it("puts no middle dot in the Incident Lab's on-screen text", () => {
    const found = offenders((source) => {
      if (!DOT_FREE.test(source.file)) return [];
      return shownText(source.tree)
        .filter((text) => text.includes("·"))
        .map((text) => `shows a middle dot in "${text.trim().slice(0, 60)}"`);
    });
    assert.deepEqual(found, []);
  });
});

/* Placement rule: the Incident Lab is two columns from 1024 px and one column below it, so a
 * direction that puts a thing "on the left" or "on the right" is false for an iPad held upright
 * or a phone. Text names the thing by the heading or label the screen shows instead. Comments
 * are not read. A "right" that means correct ("the right repair", "looks right") is not a place. */
const PLACE_FREE = /^(components\/ops\/|lib\/workshop\/|components\/site\/)/;
/* "on the right" is a place only when punctuation, the end, "of", "side" or a layout noun follows,
 * so "the right condition" and "leads to the right answer" are not read. "Right" meaning correct
 * ("the right repair", "looks right", "right owner") is no place either. "beside" and "next to"
 * are read only before a layout neighbour (steps, cards, panel, editor, map, button); a file or a
 * datum kept "beside" another ("saved beside it", "beside the reviewers' grades") is no place. */
const LAYOUT_NEIGHBOUR = "steps?|step cards|cards?|panel|editor|map|button";
const PLACEMENT: RegExp[] = [
  /\b(the|on|to|at|from|your|its) left\b/i,
  /\b(?:on|to) the right(?=\s*(?:[.,;:)!?]|$)|\s+(?:of|side|panel|card|column|edge|hand)\b)/i,
  /\bleft of\b/i,
  /\b(?:leftmost|rightmost)\b/i,
  /\b(left|right)[- ](?:hand|panel|card|column|side|edge)\b/i,
  /(?:^|[.!?]\s)(?:left|right):/i,
  new RegExp(`\\b(?:beside|next to) (?:the |your )(?:${LAYOUT_NEIGHBOUR})\\b`, "i"),
];
const LABS = join(SRC, "..", "..", "labs");

function placed(text: string): string | null {
  const flat = text.replace(/\s+/g, " ").trim();
  const hit = PLACEMENT.map((rule) => rule.exec(flat)).find(Boolean);
  return hit ? `places something by side in "${flat.slice(0, 80)}"` : null;
}

function jsonStrings(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.flatMap(jsonStrings);
  if (value && typeof value === "object") return Object.values(value).flatMap(jsonStrings);
  return [];
}

describe("placement rule", () => {
  it("says no side in the Incident Lab's on-screen text", () => {
    const found = offenders((source) => {
      if (!PLACE_FREE.test(source.file)) return [];
      return shownText(source.tree).flatMap((text) => placed(text) ?? []);
    });
    assert.deepEqual(found, []);
  });

  it("says no side in a lab's card text", () => {
    const found = readdirSync(LABS).flatMap((lab) => {
      const path = join(LABS, lab, "actions.json");
      if (!existsSync(path)) return [];
      return jsonStrings(JSON.parse(readFileSync(path, "utf8"))).flatMap(
        (text) => placed(text)?.concat(` (${lab})`) ?? [],
      );
    });
    assert.deepEqual(found, []);
  });

  it("catches the directions it exists for, and lets a correct answer be right", () => {
    for (const text of [
      "It is saved into Your SKILL.md on the left.",
      "Fix grader.py in the panel on\n   the left.",
      "Choose it on the right",
      "Take Maya from the left card to the right one.",
      "Left: what Maya sees.",
      "Read it under Your recovery receipt on the left, then go on.",
      "Pick the one on the right.",
      "Look to the right of the map.",
      "Open your left panel.",
      "Its left edge is cut off.",
      "The leftmost column is the check.",
      "The rightmost column is the result.",
      "Follow the link beside the button.",
      "Keep it next to your editor.",
      "Stay on the right.",
      "It sits on the right side.",
    ])
      assert.ok(placed(text), text);
    for (const text of [
      "Looks right. It passes, which is not a recovery.",
      "Only the right repair opens this step.",
      "Asked for the right owner.",
      "No TODO is left in your evaluator.py.",
      "The right amount and currency.",
      "You are on the right track.",
      "It points to the right condition.",
      "It leads to the right answer.",
      "Done at the right time.",
      "Accept it from the right owner.",
      "The right of the customer is kept.",
      "The old version is saved beside it as SKILL.md.before.",
      "Your grades are saved alongside the reviewers' grades.",
    ])
      assert.equal(placed(text), null, text);
  });
});

describe("choices", () => {
  const read = (file: string) => readFileSync(join(SRC, file), "utf8");
  const styles = read("components/ops/control-styles.ts");
  const style = (name: string) =>
    new RegExp(`export const ${name} =\\s*"([^"]+)"`).exec(styles)![1];

  it("gives a short answer the pill and a sentence the full-width row", () => {
    // The pill: a rounded chip at least 44 px tall that wraps in a row with its siblings.
    assert.match(style("CHOICE_PILL"), /\bmin-h-11\b/);
    assert.match(style("CHOICE_PILL"), /\brounded-\[22px\]/);
    assert.doesNotMatch(style("CHOICE_PILL"), /\bw-full\b/);
    // The row: the whole width, for answers that are sentences.
    assert.match(style("CHOICE"), /\bw-full\b/);
    assert.match(style("CHOICE"), /\bmin-h-11\b/);
  });

  it("uses the pill only for Write skill's short-answer questions, with aria-pressed", () => {
    const users = sources(SRC)
      .filter((file) => /\bCHOICE_PILL\b/.test(readFileSync(file, "utf8")))
      .map((file) => relative(SRC, file))
      .filter((file) => file !== "components/ops/control-styles.ts");
    assert.deepEqual(users, ["components/ops/skill-fill-card.tsx"]);
    const card = read("components/ops/skill-fill-card.tsx");
    assert.match(card, /aria-pressed=\{on\}[\s\S]{0,200}CHOICE_PILL\b/);
    assert.ok(card.includes("CHOICE"), "the proof picks, long sentences, keep the row");
  });

  it("keeps a pill the same width chosen or not: the mark's slot is always drawn", () => {
    const card = read("components/ops/skill-fill-card.tsx");
    const slot = /<span[^>]*data-fill-mark-slot[^>]*size-4[^>]*>/.exec(card);
    assert.ok(slot, "every pill reserves a 16 px slot for its check or cross");
    const after = card.slice(slot.index);
    assert.ok(
      after.indexOf("{on ?") > 0 && after.indexOf("{on ?") < after.indexOf("</span>"),
      "only the mark inside the slot depends on the pick",
    );
  });
  it("never lets a table cell break a code name anywhere, which squeezes its column", () => {
    // `overflow-wrap: anywhere` lets a cell's minimum width shrink to one letter, so a narrow
    // panel breaks "request_checkpoint" mid-word; `break-words` wraps only what cannot fit.
    for (const file of [
      "components/ops/policy-denials.tsx",
      "components/ops/live-receipt-panel.tsx",
    ]) {
      const cells = read(file).match(/<td[^>]*>/g) ?? [];
      assert.ok(cells.length > 0, `${file} has table cells`);
      for (const cell of cells)
        assert.doesNotMatch(cell, /wrap-anywhere|overflow-wrap:anywhere/, file);
    }
  });
});

describe("scrolling panels", () => {
  // An `sr-only` caption or span is absolutely positioned. Unless the panel that scrolls is a
  // positioning context, its containing block lies outside the scroller, so it escapes the
  // panel's clipping and stretches the document: on 24 November 2026 a wheel at the end of the
  // Evaluate panel scrolled the one-screen lab to a black page. `test:e2e:walk` measures the
  // page; this reads the source for the cause. A scroller scrolls on either axis.
  const SCROLLER = /^(.*:)?overflow-(?:x-|y-)?(?:auto|scroll)$/;
  const POSITION = /^(.*:)?(?:relative|absolute|fixed|sticky)$/;
  /** Scrollers that are positioned by something the class string does not show. */
  const POSITIONED_ELSEWHERE = [
    // A <dialog> is position: fixed in the browser's own style sheet.
    'className="m-auto max-h-[calc(100dvh-2rem)]',
    // The turned face of a flip card is transformed, which also contains its descendants.
    "flip-card-face flip-card-back",
  ];
  /** The source with its comments blanked, so prose naming a class is not read as one. */
  const code = (text: string) =>
    text
      .replace(/\/\*[\s\S]*?\*\//g, (comment) => comment.replace(/[^\n]/g, " "))
      .replace(/^\s*\/\/.*$/gm, "");
  /** Class strings in double, single or backtick quotes that name a scroller. */
  const scrollerLiterals = (text: string) =>
    code(text).match(
      /(["'`])(?:(?!\1)[^\\\n]|\\.)*overflow-(?:[xy]-)?(?:auto|scroll)(?:(?!\1)[^\\\n]|\\.)*\1/g,
    ) ?? [];
  /** The scrollers in a class string that no position class of their own variant contains. */
  const unpositioned = (literal: string) => {
    const tokens = literal.slice(1, -1).split(/\s+/);
    const positions = new Set(
      tokens.flatMap(
        (token) =>
          POSITION.exec(token)
            ?.slice(1, 2)
            .map((p) => p ?? "") ?? [],
      ),
    );
    return tokens.filter((token) => {
      const scroller = SCROLLER.exec(token);
      if (!scroller) return false;
      const variant = scroller[1] ?? "";
      // A descendant selector such as [&_pre]:overflow-x-auto styles a child, not this element.
      return !variant.startsWith("[") && !positions.has(variant) && !positions.has("");
    });
  };
  const OPS = sources(join(SRC, "components/ops")).filter((file) => !file.includes(".test."));
  it("reads the scrollers it is meant to guard", () => {
    const found = OPS.flatMap((file) => scrollerLiterals(readFileSync(file, "utf8")));
    assert.ok(found.length >= 30, `only ${found.length} scroller class strings found`);
  });
  it("makes every scrolling panel of the lab a positioning context", () => {
    const missing: string[] = [];
    for (const file of OPS) {
      const text = readFileSync(file, "utf8");
      for (const literal of scrollerLiterals(text)) {
        if (!unpositioned(literal).length) continue;
        const at = text.indexOf(literal);
        const context = text.slice(Math.max(0, at - 20), at + literal.length);
        if (POSITIONED_ELSEWHERE.some((known) => context.includes(known))) continue;
        missing.push(`${relative(SRC, file)}: ${literal.slice(0, 80)}`);
      }
    }
    assert.deepEqual(missing, [], "a scroller without relative, absolute, fixed or sticky");
  });
  it("accepts a position class only of the scroller's own variant", () => {
    assert.deepEqual(unpositioned('"relative overflow-y-auto"'), []);
    assert.deepEqual(unpositioned('"lg:relative lg:overflow-y-auto"'), []);
    assert.deepEqual(unpositioned('"lg:relative overflow-y-auto"'), ["overflow-y-auto"]);
    assert.deepEqual(unpositioned('"hover:relative overflow-x-auto"'), ["overflow-x-auto"]);
    assert.deepEqual(unpositioned('"overflow-auto lg:relative"'), ["overflow-auto"]);
    assert.deepEqual(unpositioned('"[&_pre]:overflow-x-auto"'), []);
  });
  it("reads single-quoted strings and ignores comments", () => {
    assert.equal(scrollerLiterals("const A = 'min-h-0 overflow-x-scroll';").length, 1);
    assert.equal(scrollerLiterals("// an overflow-y-auto panel\nconst A = 1;").length, 0);
    assert.equal(scrollerLiterals('/* "overflow-y-auto" */ const A = 1;').length, 0);
  });
});
