import { db } from "@/lib/db";

export const dynamic = "force-dynamic";

export default async function Page() {
  const visits = await db.visit.findMany({ orderBy: { visitedAt: "desc" }, take: 50 });
  return (
    <main>
      <h1>Site visits</h1>
      <ul>
        {visits.map((v) => (
          <li key={v.id}>
            {v.site}, {v.visitedAt.toISOString().slice(0, 10)}
          </li>
        ))}
      </ul>
    </main>
  );
}
