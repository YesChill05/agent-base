// Test-only single session. All data disappears when this process exits.
import { PGlite } from "@electric-sql/pglite";
import { createInterface } from "node:readline";
import { readFile } from "node:fs/promises";

const db = new PGlite();
const schema = await readFile(new URL("../../db/001_init.sql", import.meta.url), "utf8");
await db.exec(schema);
await db.exec(schema); // A second initialization must also succeed.

for await (const line of createInterface({ input: process.stdin })) {
  const { sql, values } = JSON.parse(line);
  try {
    const { rows } = await db.query(sql, values);
    console.log(JSON.stringify({ rows }));
  } catch (error) {
    console.log(JSON.stringify({ code: error.code, error: error.message }));
  }
}
await db.close();
