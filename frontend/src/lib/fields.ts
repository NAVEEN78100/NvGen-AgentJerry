import type { FieldKey } from './types'

/** One colour language across the product: the colour a phrase gets in the
 * annotated sentence is the colour of the field it became and of the workflow
 * steps that use it. */
export const FIELD: Record<FieldKey, { fg: string; bg: string; ring: string; name: string }> = {
  trigger:   { fg: 'text-f-trigger',   bg: 'bg-f-triggerbg',   ring: 'decoration-f-trigger',   name: 'When' },
  data:      { fg: 'text-f-data',      bg: 'bg-f-databg',      ring: 'decoration-f-data',      name: 'Data' },
  audience:  { fg: 'text-f-audience',  bg: 'bg-f-audiencebg',  ring: 'decoration-f-audience',  name: 'Who' },
  action:    { fg: 'text-f-action',    bg: 'bg-f-actionbg',    ring: 'decoration-f-action',    name: 'Does' },
  approval:  { fg: 'text-f-approval',  bg: 'bg-f-approvalbg',  ring: 'decoration-f-approval',  name: 'Safety' },
  knowledge: { fg: 'text-f-knowledge', bg: 'bg-f-knowledgebg', ring: 'decoration-f-knowledge', name: 'Knows' },
  memory:    { fg: 'text-f-memory',    bg: 'bg-f-memorybg',    ring: 'decoration-f-memory',    name: 'Remembers' },
  output:    { fg: 'text-f-output',    bg: 'bg-f-outputbg',    ring: 'decoration-f-output',    name: 'Output' },
}

/** Workflow tool category -> field colour */
export const CATEGORY_FIELD: Record<string, FieldKey> = {
  data: 'data', audience: 'audience', memory: 'memory', knowledge: 'knowledge', ai: 'action',
  safety: 'approval', approval: 'approval', action: 'output', output: 'output',
}

/** Field colours for inline styles; they follow the light/dark theme. */
export const HEX: Record<FieldKey, string> = Object.fromEntries(
  (Object.keys(FIELD) as FieldKey[]).map(k => [k, `rgb(var(--f-${k}))`])) as Record<FieldKey, string>

export const BG: Record<FieldKey, string> = Object.fromEntries(
  (Object.keys(FIELD) as FieldKey[]).map(k => [k, `rgb(var(--f-${k}bg))`])) as Record<FieldKey, string>
