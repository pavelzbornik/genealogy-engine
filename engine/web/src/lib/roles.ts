// Event participant roles, split by what they say about the person.
//
// OWN_ROLES: the event is the person's own (their baptism, burial, marriage, or a
//   residence they share as household head or member).
// MARRIAGE_ROLES: the two people a marriage event joins.
// PRESENT_ROLES: the person took part alive (ontology `must_be_alive`), so the
//   event places them somewhere at a date, but it is someone else's event.
// Every other role (father, mother, spouse, child, mentioned) only links the person
// to someone else's event. A father can be "feu", a spouse the widow at a burial,
// so these never stand for the person's own life events, places or trades.

export const OWN_ROLES: ReadonlySet<string> = new Set(['principal', 'groom', 'bride', 'household_head', 'resident']);
export const MARRIAGE_ROLES: ReadonlySet<string> = new Set(['principal', 'groom', 'bride']);
export const PRESENT_ROLES: ReadonlySet<string> = new Set(['godparent', 'witness', 'midwife', 'officiant', 'heir']);

export const isOwnRole = (role: unknown): boolean => OWN_ROLES.has(String(role || ''));
export const placesPerson = (role: unknown): boolean =>
  OWN_ROLES.has(String(role || '')) || PRESENT_ROLES.has(String(role || ''));

export const sqlRoleList = (roles: ReadonlySet<string>): string =>
  Array.from(roles).map((r) => `'${r}'`).join(', ');
