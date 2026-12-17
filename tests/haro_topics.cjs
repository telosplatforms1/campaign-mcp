const assert = require("node:assert/strict");
const match = require("../src/campaign_mcp/haro_ui/topics.js");
const topics = ["AI agent", "AI gateway", "agent sandboxes", "LLM", "Zep", "inference"];
assert.deepEqual(match({body:"Paying installments with a zeppelin logo."},topics),[]);
assert.deepEqual(match({body:"AI agents and AI-gateways supporting LLMs"},topics),["AI agent","AI gateway","LLM"]);
assert.deepEqual(match({body:"Managed agent sandbox", category:"Inference"},topics),["agent sandboxes","inference"]);
assert.deepEqual(match({body:"An AI gateway",rules:"Use a real example"},topics),["AI gateway"]);
assert.deepEqual(match({body:"No signal"},["a+b","("]),[]);
console.log("Topic boundary, punctuation and plural checks passed");
