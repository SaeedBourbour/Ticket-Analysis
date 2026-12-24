import { evaluateFormula, formatFormulaResult } from "../src/lib/formula";

const data = {
  total: 10,
  used: 4,
  servers: [{ cpu: 10 }, { cpu: 20 }],
  state_of_risk: "Normal",
};

const checks: Array<[string, unknown]> = [
  [String(evaluateFormula("value", data, "state_of_risk")), "Normal"],
  [String(evaluateFormula("count(servers)", data)), "2"],
  [String(evaluateFormula('sum(servers, "cpu")', data)), "30"],
  [String(evaluateFormula("used/total*100", data)), "40"],
  [formatFormulaResult(evaluateFormula("round(used/total*100,1)", data), "%"), "40%"],
];

for (const [got, want] of checks) {
  if (got !== want) {
    console.error("FAIL", { got, want });
    process.exit(1);
  }
}
console.log("formula smoke ok");
