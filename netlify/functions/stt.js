const { json, preflight, readJson } = require("./_shared");

exports.handler = async (event) => {
  if (event.httpMethod === "OPTIONS") return preflight();
  if (event.httpMethod !== "POST") return json(405, { detail: "POST audio" });

  const key = (process.env.XAI_API_KEY || "").trim();
  if (!key) {
    return json(409, {
      detail: "No XAI_API_KEY. In Chrome/Safari the mic uses built-in speech recognition instead.",
    });
  }

  const body = readJson(event);
  const b64 = String(body.audio || "").replace(/^data:[^;]+;base64,/, "");
  if (!b64) return json(400, { detail: "audio is required" });

  let buf;
  try {
    buf = Buffer.from(b64, "base64");
  } catch {
    return json(400, { detail: "invalid audio" });
  }
  if (!buf.length) return json(400, { detail: "empty audio" });

  const mime = String(body.mime || "audio/webm");
  const ext = mime.includes("mp4") ? "mp4" : mime.includes("mpeg") ? "mp3" : "webm";
  const form = new FormData();
  form.append("file", new Blob([buf], { type: mime }), `clip.${ext}`);
  form.append("model", "grok-stt");

  try {
    const resp = await fetch("https://api.x.ai/v1/stt", {
      method: "POST",
      headers: { Authorization: `Bearer ${key}` },
      body: form,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) return json(502, { detail: data.error?.message || data.detail || "SpaceXAI STT failed" });
    const text = String(data.text || "").trim();
    if (!text) return json(422, { detail: "Empty transcript" });
    return json(200, { text, provider: "SpaceXAI" });
  } catch (err) {
    return json(502, { detail: err.message || "STT gateway error" });
  }
};
