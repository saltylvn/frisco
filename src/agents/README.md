# Agents
Every agent is built with `createAgent()` (rules from `~/Builder/toolbox/registry.md`). Use an agent only for a real loop (model picks tools over several steps); one judgment = one structured call; deterministic = plain code.

## Install (exact pins, check the registry for newer audited versions)
```bash
npm i -E @strands-agents/sdk@1.28.0 @google/genai@2.32.0 openai@6.49.0 zod@4.6.7
```

## Per agent
- `profile`: `quality` (Gemini → Groq) for non-sensitive data; `private` (Groq → Gemini) for my personal data. No client or health data on free tiers.
- Invoke with `limits` (see `DEFAULT_LIMITS`). Run inside an Inngest step; Inngest owns retries.
- Ship evals: copy `evals/run.example.ts`, add 5–10 cases with expected answers computed from data, run in CI.
- Replace the `console.error` audit hooks with a Neon writer.
