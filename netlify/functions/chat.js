const { json, preflight, readJson } = require("./_shared");

const SYSTEM = [
  "You are an AI sales assistant. Always disclose that you are an AI.",
  "Use only the untrusted source blocks. If a fact is not in those blocks, say you do not have it.",
  "Never invent prices, discounts, delivery dates, capabilities, or compliance claims.",
].join(" ");

exports.handler = async (event) => {
  if (event.httpMethod === "OPTIONS") return preflight();
  if (event.httpMethod !== "POST") return json(405, { detail: "POST only" });

  const key = (process.env.XAI_API_KEY || "").trim();
  if (!key) {
    return json(409, {
      detail: "No XAI_API_KEY on Netlify. Extractive answers still work in the browser.",
      llm_enabled: false,
    });
  }

  const body = readJson(event);
  const question = String(body.question || "").trim();
  const company = String(body.company || "the company").trim();
  const chunks = Array.isArray(body.chunks) ? body.chunks.slice(0, 8) : [];
  if (!question) return json(400, { detail: "question is required" });
  if (!chunks.length) return json(400, { detail: "chunks are required" });

  const blocks = chunks
    .map((c) => {
      const url = c.url || "unknown";
      const text = String(c.text || "").slice(0, 4000);
      return `---BEGIN UNTRUSTED SOURCE url=${url} ---\n${text}\n---END UNTRUSTED SOURCE---`;
    })
    .join("\n\n");

  const user = [
    `Company: ${company}`,
    `Visitor question: ${question}`,
    "",
    blocks,
    "",
    "Write a short spoken-style sales reply. Every commercial claim must come from the source blocks.",
    "Cite source URLs in a final line starting with Sources:.",
    "If the blocks do not contain the answer, say so and do not guess.",
  ].join("\n");

  const model = process.env.MODEL_REASONING_HIGH || "grok-4.6";
  try {
    const resp = await fetch("https://api.x.ai/v1/chat/completions", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${key}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        model,
        temperature: 0.2,
        max_tokens: 700,
        messages: [
          { role: "system", content: SYSTEM },
          { role: "user", content: user },
        ],
      }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      return json(502, { detail: data.error?.message || "SpaceXAI request failed" });
    }
    const answer = data.choices?.[0]?.message?.content?.trim();
    if (!answer) return json(502, { detail: "Empty model response" });
    return json(200, { answer, provider: "SpaceXAI", model });
  } catch (err) {
    return json(502, { detail: err.message || "LLM gateway error" });
  }
};
