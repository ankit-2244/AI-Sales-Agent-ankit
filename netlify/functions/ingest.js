const { json, preflight, readJson } = require("./_shared");

const SKIP = /\.(jpg|jpeg|png|gif|svg|webp|css|js|zip|mp4|woff2?)$/i;

function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

function sameHost(a, b) {
  return hostOf(a) && hostOf(a) === hostOf(b);
}

function classify(url, title, text) {
  const path = (() => {
    try {
      return new URL(url).pathname.toLowerCase();
    } catch {
      return "";
    }
  })();
  const fname = path.split("/").filter(Boolean).pop() || "";
  const stem = fname.replace(/\.(html?|php|aspx)$/i, "");
  if (!stem || stem === "index" || stem === "home") return "home";
  const blob = `${stem} ${title} ${text.slice(0, 800)}`.toLowerCase();
  const rules = [
    ["pricing", ["pricing", "price", "plans", "cost"]],
    ["product", ["product", "products", "feature", "services"]],
    ["about", ["about", "company", "team"]],
    ["contact", ["contact", "support"]],
    ["legal", ["legal", "privacy", "terms", "warranty", "policy"]],
    ["docs", ["docs", "documentation", "faq"]],
    ["blog", ["blog", "news"]],
  ];
  for (const [type, keys] of rules) {
    if (keys.some((k) => stem === k || stem.startsWith(`${k}-`) || new RegExp(`\\b${k}\\b`).test(blob))) {
      return type;
    }
  }
  return "other";
}

function htmlToText(html, base) {
  const noScript = String(html)
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<style[\s\S]*?<\/style>/gi, " ");
  const titleMatch = noScript.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
  const title = titleMatch ? titleMatch[1].replace(/<[^>]+>/g, " ").trim() : base;
  const parts = [];
  const tagRe = /<(h1|h2|h3|p|li|td|th)[^>]*>([\s\S]*?)<\/\1>/gi;
  let m;
  while ((m = tagRe.exec(noScript))) {
    const line = m[2].replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
    if (line) parts.push(m[1].startsWith("h") ? `\n${line}\n` : line);
  }
  const text = parts.join("\n\n").replace(/\n{3,}/g, "\n\n").trim();
  const links = [];
  const aRe = /<a[^>]+href=["']([^"']+)["']/gi;
  while ((m = aRe.exec(noScript))) {
    try {
      const href = new URL(m[1], base).href.split("#")[0];
      if (!SKIP.test(href)) links.push(href);
    } catch {
      /* ignore */
    }
  }
  return { title: title || base, text, links: [...new Set(links)] };
}

async function fetchPage(url, ms = 4000) {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), ms);
  try {
    const resp = await fetch(url, {
      redirect: "follow",
      signal: ctrl.signal,
      headers: { "User-Agent": "EntermindSalesRAG/1.0 (+netlify ingest)" },
    });
    if (!resp.ok) return null;
    const ctype = resp.headers.get("content-type") || "";
    if (!/html|text\//i.test(ctype) && !/\.html?$/i.test(url)) return null;
    const html = await resp.text();
    return { finalUrl: resp.url || url, html };
  } catch {
    return null;
  } finally {
    clearTimeout(t);
  }
}

exports.handler = async (event) => {
  if (event.httpMethod === "OPTIONS") return preflight();
  if (event.httpMethod !== "GET" && event.httpMethod !== "POST") {
    return json(405, { detail: "POST a url" });
  }
  const body = event.httpMethod === "GET" ? { url: event.queryStringParameters?.url } : readJson(event);
  const start = String(body.url || "").trim();
  const limit = Math.min(Math.max(Number(body.max_pages) || 6, 1), 8);
  if (!/^https?:\/\//i.test(start)) return json(400, { detail: "url must start with http:// or https://" });

  const seen = new Set();
  const queue = [start];
  const pages = [];
  while (queue.length && pages.length < limit) {
    const url = queue.shift();
    if (!url || seen.has(url) || !sameHost(start, url)) continue;
    seen.add(url);
    const got = await fetchPage(url);
    if (!got) continue;
    const parsed = htmlToText(got.html, got.finalUrl);
    if (parsed.text.length < 40) continue;
    pages.push({
      url: got.finalUrl,
      title: parsed.title,
      text: parsed.text.slice(0, 20000),
      page_type: classify(got.finalUrl, parsed.title, parsed.text),
    });
    const fresh = parsed.links.filter((link) => !seen.has(link) && sameHost(start, link));
    const hot = [];
    const rest = [];
    for (const link of fresh) {
      if (/pricing|price|plans?/i.test(link)) hot.push(link);
      else rest.push(link);
    }
    queue.unshift(...hot);
    queue.push(...rest);
  }

  if (!pages.length) {
    return json(422, { detail: "No usable pages. The site may block crawlers or need JavaScript." });
  }
  const home = pages.find((p) => p.page_type === "home") || pages[0];
  const name = (home.title || hostOf(start)).split(/[-|–]/)[0].trim() || hostOf(start);
  return json(200, { name, url: start, source: "web", pages });
};
