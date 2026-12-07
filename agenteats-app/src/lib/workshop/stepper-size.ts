/* What makes the lab stepper pick its form again: the bar's width, and the size of one rem. A
 * text-only zoom or a browser font-size change moves the second and leaves the first alone, yet
 * widens every step's text. A probe one rem wide watches it; the steps themselves are not
 * watched, because a change of form resizes them and would make the bar measure forever. */

export type StepperSize = { bar: number; rem: number };

const whole = (value: number) => Math.round(value);
/** A rem is compared to a hundredth of a pixel, so a 16 px to 16.4 px change counts. */
const hundredth = (value: number) => Math.round(value * 100);

export function stepperSizeChanged(before: StepperSize, after: StepperSize): boolean {
  return whole(before.bar) !== whole(after.bar) || hundredth(before.rem) !== hundredth(after.rem);
}
