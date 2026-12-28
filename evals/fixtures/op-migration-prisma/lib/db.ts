import { PrismaClient } from "@prisma/client";

const store = globalThis as unknown as { db?: PrismaClient };

export const db = store.db ?? new PrismaClient();
if (process.env.NODE_ENV !== "production") store.db = db;
