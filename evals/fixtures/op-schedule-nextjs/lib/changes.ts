export type Change = { page: string; author: string; at: string };

// The pages of the handbook that changed since a time, newest first.
export async function changesSince(since: Date): Promise<Change[]> {
  const all: Change[] = [
    { page: "Expenses", author: "Sam", at: "2026-12-14T10:12:00Z" },
    { page: "Holidays", author: "Ana", at: "2026-12-15T16:40:00Z" },
  ];
  return all.filter((c) => new Date(c.at) > since).reverse();
}
