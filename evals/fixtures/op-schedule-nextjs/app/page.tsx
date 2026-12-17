import { changesSince } from "@/lib/changes";

export default async function Page() {
  const changes = await changesSince(new Date(0));
  return (
    <main>
      <h1>Handbook</h1>
      <ul>{changes.map((c) => <li key={c.page + c.at}>{c.page}, by {c.author}</li>)}</ul>
    </main>
  );
}
