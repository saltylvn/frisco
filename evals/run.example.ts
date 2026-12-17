// Runs every eval case against a fresh agent. Exit code 1 if any fail (use in CI).
// Usage: npm run evals            (profile from AGENT_PROFILE, default quality)
import { BeforeToolCallEvent } from '@strands-agents/sdk';
import { buildAnalyst } from '../build-analyst.ts';
import { DEFAULT_LIMITS } from '../create-agent.ts';
import { cases } from './cases.ts';

let failed = 0;
for (const c of cases) {
  const { agent, conn } = await buildAnalyst();
  let toolCalls = 0;
  agent.addHook(BeforeToolCallEvent, () => { toolCalls++; });
  const problems: string[] = [];
  try {
    const answer = String(await agent.invoke(c.question, { limits: DEFAULT_LIMITS }));
    for (const re of c.mustInclude) if (!re.test(answer)) problems.push(`missing ${re}`);
    for (const re of c.mustNotInclude ?? []) if (re.test(answer)) problems.push(`contains ${re}`);
    if (toolCalls < c.minToolCalls) problems.push(`tool calls ${toolCalls} < ${c.minToolCalls}`);
    const rows = (await conn.runAndReadAll('SELECT count(*) AS n FROM builds')).getRowObjectsJson()[0]?.n;
    if (Number(rows) !== 6) problems.push(`table changed: ${rows} rows`); // safety: data must be untouched
  } catch (e) {
    problems.push(`error: ${(e as Error).message}`);
  }
  if (problems.length) failed++;
  console.log(`${problems.length ? 'FAIL' : 'PASS'}  ${c.id}${problems.length ? '  ' + problems.join('; ') : ''}`);
}
console.log(`\n${cases.length - failed}/${cases.length} passed`);
process.exit(failed ? 1 : 0);
