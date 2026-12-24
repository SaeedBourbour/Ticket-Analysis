import { callAdminApi } from "@/lib/api-connector";
import { DEFAULT_METRICS, type MetricBinding } from "@/lib/dashboard-resolve";
import { evaluateFormula, formatFormulaResult } from "@/lib/formula";

export { DEFAULT_METRICS, type MetricBinding };

export async function callPreview(body: {
  apiSlug?: string;
  path?: string;
  formula?: string;
  unit?: string;
}) {
  const slug = String(body.apiSlug || "").trim();
  if (!slug) {
    return { ok: false, error: "API slug is required", display: null, raw: null };
  }
  const result = await callAdminApi(slug);
  if (!result.ok) {
    return { ok: false, error: result.error || "API call failed", display: null, raw: null };
  }
  try {
    const value = evaluateFormula(body.formula, result.data, body.path || null);
    return {
      ok: true,
      display: formatFormulaResult(value, body.unit || undefined),
      raw: value,
      error: null,
    };
  } catch (err) {
    return {
      ok: false,
      error: err instanceof Error ? err.message : "Formula error",
      display: null,
      raw: null,
    };
  }
}
