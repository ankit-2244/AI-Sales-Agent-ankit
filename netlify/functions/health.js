const { json } = require("./_shared");

exports.handler = async () => {
  const key = (process.env.XAI_API_KEY || "").trim();
  return json(200, {
    ok: true,
    host: "netlify",
    gateway: {
      llm_enabled: Boolean(key),
      provider: key ? "SpaceXAI" : "extractive-fallback",
      aliases: {
        "reasoning-high": process.env.MODEL_REASONING_HIGH || "grok-4.6",
        "reasoning-fast": process.env.MODEL_REASONING_FAST || "grok-4.5",
      },
    },
  });
};
