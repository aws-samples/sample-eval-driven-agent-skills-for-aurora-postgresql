import { personById } from "./people.ts";
import { leadCustomerOf, type WeekId } from "./week.ts";

/** The first name of the lab's lead customer ("Maya"), the one whose prepared order the
 * participant places. */
export function leadFirstName(lab: WeekId): string {
  const lead = leadCustomerOf(lab);
  const name = personById(lead.person_id)?.name ?? lead.person_id;
  return name.split(" ")[0];
}
