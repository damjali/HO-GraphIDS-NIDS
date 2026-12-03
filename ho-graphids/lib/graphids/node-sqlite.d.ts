// @types/node 20 predates node:sqlite (built into the Node 22.5+ that runs this app).
// Only what lib/graphids/flows.ts uses.
declare module "node:sqlite" {
  export class DatabaseSync {
    constructor(path: string, options?: { readOnly?: boolean });
    prepare(sql: string): {
      all(...params: (string | number)[]): unknown[];
      get(...params: (string | number)[]): unknown;
    };
    close(): void;
  }
}
