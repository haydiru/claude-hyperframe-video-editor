// Shared parsing of a HyperFrames root index.html: timed elements and their
// absolute start times. Used by validate-beat-sync.mjs and contact-sheet.mjs.

const attrOf = (tag, name) => tag.match(new RegExp(`\\b${name}\\s*=\\s*["']([^"']*)["']`, 'i'))?.[1];

/** Every sub-composition entry (div/template with data-composition-src). Throws on malformed entries. */
export function parseSubCompositions(html) {
  const beatRe = /<(?:div|template)\b[^>]*\bdata-composition-src\s*=\s*["'][^"']+["'][^>]*>/gi;
  const beats = [];
  for (const m of html.matchAll(beatRe)) {
    const id = attrOf(m[0], 'id'), src = attrOf(m[0], 'data-composition-src');
    const startExpr = attrOf(m[0], 'data-start'), duration = Number(attrOf(m[0], 'data-duration'));
    if (!id || startExpr == null || !Number.isFinite(duration) || duration <= 0) throw new Error('Every sub-composition needs id, data-start, and a positive data-duration');
    if (beats.some(b => b.id === id)) throw new Error(`Duplicate beat id: ${id}`);
    beats.push({ id, src, startExpr: startExpr.trim(), duration });
  }
  return beats;
}

/**
 * Every visual timed element (div/template with data-start and data-duration),
 * including the root composition and inline clips. Lenient: malformed entries are skipped.
 */
export function parseTimedElements(html) {
  const out = [];
  const seen = new Set();
  for (const m of html.matchAll(/<(div|template)\b[^>]*\bdata-start\s*=[^>]*>/gi)) {
    const tag = m[0];
    const startExpr = attrOf(tag, 'data-start'), duration = Number(attrOf(tag, 'data-duration'));
    if (startExpr == null || !Number.isFinite(duration) || duration <= 0) continue;
    let id = attrOf(tag, 'id') || attrOf(tag, 'data-composition-id') || `clip-${out.length + 1}`;
    if (seen.has(id)) id = `${id}-${out.length + 1}`;
    seen.add(id);
    out.push({
      id,
      startExpr: startExpr.trim(),
      duration,
      src: attrOf(tag, 'data-composition-src') ?? null,
      compositionId: attrOf(tag, 'data-composition-id') ?? null,
      track: attrOf(tag, 'data-track-index') ?? null,
    });
  }
  return out;
}

/**
 * Resolve absolute starts. data-start may be a number, "id" (starts when id ends),
 * or "id + N" / "id - N" (offset from id's start).
 */
export function resolveStarts(items, { strict = true } = {}) {
  const byId = new Map(items.map(b => [b.id, b]));
  const resolved = new Map();
  const errors = [];
  function resolveOne(id, stack = new Set()) {
    if (resolved.has(id)) return resolved.get(id);
    if (stack.has(id)) throw new Error(`Circular data-start reference at ${id}`);
    stack.add(id);
    const b = byId.get(id);
    if (!b) throw new Error(`Unknown beat id referenced: ${id}`);
    const expr = b.startExpr;
    if (/^-?\d+(\.\d+)?$/.test(expr)) {
      const v = parseFloat(expr);
      resolved.set(id, v);
      return v;
    }
    const refMatch = expr.match(/^([a-z][a-z0-9_-]*?)\s*([+\-]\s*\d+(?:\.\d+)?)?$/i);
    if (!refMatch) throw new Error(`Cannot parse data-start="${expr}" on ${id}`);
    const refStart = resolveOne(refMatch[1], stack);
    const refBeat = byId.get(refMatch[1]);
    const v = refMatch[2] == null
      ? (refBeat ? refStart + refBeat.duration : refStart)
      : refStart + parseFloat(refMatch[2].replace(/\s+/g, ''));
    resolved.set(id, v);
    return v;
  }
  for (const b of items) {
    try { resolveOne(b.id); } catch (error) {
      if (strict) throw error;
      errors.push(`${b.id}: ${error.message}`);
    }
  }
  return strict ? resolved : { starts: resolved, errors };
}
