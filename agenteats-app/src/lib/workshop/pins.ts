/** Whether the pinned heading row and step end would leave a quarter of the column or less for
 * the task: at very large text on a short window they are left in the flow instead. */
export function pinsOff(pinned: number, column: number): boolean {
  return column > 0 && pinned > column * 0.75;
}
