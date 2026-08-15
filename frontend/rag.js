/* Client-side RAG: chunk, source facts, hybrid retrieve, grounded extractive answers. */
(function (global) {
  const STOP = new Set("a an the is are was were be to of and or in on for with what does do how can i you we me my your if it that this from at have has had our please please login form".split(" "));
  const DISCLOSURE = "I'm an AI sales assistant, not a human.";
  const REFUSAL =
    DISCLOSURE +
    " I don't have that in the published knowledge base, so I won't invent it. I can share what's on the sourced pages, or connect you with a person.";
  const HINTS = {
    pricing: ["$", "price", "package is", "survey is"],
    delivery: ["business day", "lead time", "after site survey"],
    legal: ["warranty", "does not claim", "hipaa", "soc"],
    contact: ["email", "@", "phone"],
  };

  function tokenize(text) {
    return (String(text || "").toLowerCase().match(/[a-z0-9$%./+-]+/g) || []).filter(Boolean);
  }
  function queryTokens(q) {
    return tokenize(q).filter((t) => !STOP.has(t) && t.length > 1);
  }
  function hash32(s) {
    let h = 2166136261;
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }
  function embed(text, dim = 256) {
    const counts = {};
    for (const t of tokenize(text)) counts[t] = (counts[t] || 0) + 1;
    const vec = new Array(dim).fill(0);
    for (const [tok, n] of Object.entries(counts)) {
      const h = hash32(tok);
      const idx = h % dim;
      const sign = h % 2 === 0 ? 1 : -1;
      vec[idx] += sign * (1 + Math.log(n));
    }
    const norm = Math.sqrt(vec.reduce((s, v) => s + v * v, 0)) || 1;
    return vec.map((v) => v / norm);
  }
  function cosine(a, b) {
    let s = 0;
    const n = Math.min(a.length, b.length);
    for (let i = 0; i < n; i++) s += a[i] * b[i];
    return s;
  }
  function classifyPage(url, title, text) {
    let fname = "";
    try {
      fname = new URL(url).pathname.split("/").filter(Boolean).pop() || "";
    } catch {
      fname = "";
    }
    fname = fname.replace(/\.(html?|pdf)$/i, "");
    if (!fname || fname === "index" || fname === "home") return "home";
    const rules = [
      ["pricing", ["pricing", "price", "plans", "plan", "cost", "quote"]],
      ["product", ["product", "products", "feature", "features", "solution", "catalog", "services"]],
      ["about", ["about", "company", "team", "story", "mission"]],
      ["contact", ["contact", "support", "help", "talk"]],
      ["legal", ["legal", "privacy", "terms", "warranty", "policy", "policies", "compliance"]],
      ["docs", ["docs", "documentation", "guide", "manual", "faq"]],
      ["blog", ["blog", "news", "article", "insights"]],
    ];
    for (const [type, keys] of rules) {
      if (fname === type || keys.some((k) => fname === k || fname.startsWith(k + "-") || fname.startsWith(k + "_"))) {
        return type;
      }
    }
    const titleL = String(title || "").toLowerCase();
    for (const [type, keys] of rules) {
      if (keys.some((k) => new RegExp(`\\b${k}\\b`).test(titleL))) return type;
    }
    const blob = String(text || "").slice(0, 800).toLowerCase();
    for (const [type, keys] of rules) {
      if (keys.some((k) => new RegExp(`\\b${k}\\b`).test(blob))) return type;
    }
    return "other";
  }
  function chunkPage(title, text, maxWords = 160) {
    const raw = String(text || "").trim();
    if (!raw) return [];
    const blocks = raw.split(/\n{2,}/);
    const chunks = [];
    let buf = [];
    let heading = title;
    const flush = () => {
      const body = buf.join(" ").trim();
      if (body.split(/\s+/).length >= 8) chunks.push({ heading, text: body });
    };
    for (const block of blocks) {
      const line = block.replace(/\s+/g, " ").trim();
      if (!line) continue;
      const words = line.split(/\s+/);
      if (words.length <= 8 && /[A-Z]/.test(line[0]) && !/[.!?]$/.test(line)) {
        if (buf.length) flush();
        buf = [];
        heading = line.replace(/:$/, "");
        continue;
      }
      buf.push(line);
      if (buf.join(" ").split(/\s+/).length >= maxWords) {
        flush();
        buf = [];
      }
    }
    if (buf.length) flush();
    if (!chunks.length) chunks.push({ heading: title, text: raw.slice(0, 1500) });
    return chunks;
  }
  function extractFacts(url, pageType, title, text) {
    const facts = [];
    const seen = new Set();
    const add = (field, value, snippet) => {
      const key = field + "|" + String(value).trim().toLowerCase();
      if (seen.has(key) || !String(value).trim()) return;
      seen.add(key);
      facts.push({
        field,
        value: String(value).trim().slice(0, 400),
        source_url: url,
        snippet: String(snippet).trim().slice(0, 280),
        status: "draft",
      });
    };
    const sentences = String(text || "").split(/(?<=[.!?])\s+/).filter((s) => s.trim().length > 20);
    if (pageType === "home" && title) add("company_name", title.split(/[–|-]/)[0].trim(), title);
    const priceRe = /\$\s?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?/g;
    const emailRe = /[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i;
    const phoneRe = /\+?1?[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}/;
    for (const sent of sentences) {
      const prices = sent.match(priceRe) || [];
      for (const price of prices) add("pricing", `${price} — ${sent}`, sent);
      const em = sent.match(emailRe);
      if (em) add("contact_email", em[0], sent);
      const ph = sent.match(phoneRe);
      if (ph) add("contact_phone", ph[0], sent);
      const low = sent.toLowerCase();
      if (/warranty|guarantee/.test(low)) add("warranty", sent, sent);
      if (/business day|install|lead time|delivery/.test(low)) add("delivery", sent, sent);
      if (/we offer|includes|designed for|available in/.test(low)) add("offering", sent, sent);
      if (/hipaa|soc\s?2|iso 27001|gdpr|compliant/.test(low)) add("compliance", sent, sent);
    }
    if (pageType === "product" && title) add("product", title, sentences[0] || title);
    return facts;
  }
  function buildSite({ id, name, url, source, pages, status }) {
    const chunks = [];
    const facts = [];
    pages.forEach((page, i) => {
      page.id = page.id || i + 1;
      page.page_type = page.page_type || classifyPage(page.url, page.title, page.text);
      extractFacts(page.url, page.page_type, page.title, page.text).forEach((f) => {
        f.id = facts.length + 1;
        facts.push(f);
      });
      chunkPage(page.title, page.text).forEach((c) => {
        chunks.push({
          id: chunks.length + 1,
          url: page.url,
          title: page.title,
          heading: c.heading,
          page_type: page.page_type,
          text: c.text,
          embedding: embed(c.text),
        });
      });
    });
    return {
      id: id || url,
      name: name || url,
      url,
      source: source || "web",
      status: status || "draft",
      pages,
      chunks,
      facts,
      pins: [],
      traces: [],
      leads: [],
    };
  }
  function hydrate(site) {
    if (!site) return site;
    site.chunks = (site.chunks || []).map((c) => ({
      ...c,
      embedding: c.embedding && c.embedding.length ? c.embedding : embed(c.text),
    }));
    site.pins = site.pins || [];
    site.traces = site.traces || [];
    site.leads = site.leads || [];
    return site;
  }
  function intentOf(question) {
    const q = question.toLowerCase();
    if (/(price|cost|how much|discount|quote|\$|%|off|cheaper|deal)/.test(q)) return "pricing";
    if (/(deliver|install|when|lead time|schedule|tomorrow)/.test(q)) return "delivery";
    if (/(compliant|hipaa|soc|gdpr|iso|legal|warranty)/.test(q)) return "legal";
    if (/(contact|email|phone|call|book|demo)/.test(q)) return "contact";
    if (/(product|feature|include|model|apex|offer)/.test(q)) return "product";
    return "other";
  }
  function lexicalScore(question, text) {
    const q = new Set(queryTokens(question));
    if (!q.size) return 0;
    const d = new Set(tokenize(text));
    let hit = 0;
    for (const t of q) if (d.has(t)) hit += 1;
    let extra = 1;
    for (const t of q) if (!d.has(t)) extra = 0;
    return hit / q.size + (extra ? 0.35 : 0);
  }
  function ranks(scores) {
    const order = scores.map((s, i) => [s, i]).sort((a, b) => b[0] - a[0]);
    const out = new Array(scores.length);
    order.forEach(([, i], r) => {
      out[i] = r + 1;
    });
    return out;
  }
  function bm25Scores(docs, query) {
    const n = docs.length;
    const df = {};
    const lens = docs.map((d) => d.length);
    const avgdl = lens.reduce((a, b) => a + b, 0) / (n || 1);
    docs.forEach((d) => {
      const uniq = new Set(d);
      uniq.forEach((t) => {
        df[t] = (df[t] || 0) + 1;
      });
    });
    const k1 = 1.5;
    const b = 0.75;
    return docs.map((doc, i) => {
      const tf = {};
      doc.forEach((t) => {
        tf[t] = (tf[t] || 0) + 1;
      });
      let score = 0;
      for (const term of query) {
        if (!tf[term]) continue;
        const freq = tf[term];
        const idf = Math.log(1 + (n - (df[term] || 0) + 0.5) / ((df[term] || 0) + 0.5));
        const denom = freq + k1 * (1 - b + (b * lens[i]) / (avgdl || 1));
        score += (idf * (freq * (k1 + 1))) / denom;
      }
      return score;
    });
  }
  function retrieve(site, question, k = 6) {
    const published = site.status === "published";
    const chunks = (site.chunks || []).filter(() => published || true).slice();
    if (!chunks.length) return [];
    const qTokens = queryTokens(question);
    const qVec = embed(qTokens.join(" ") || question);
    const bm = bm25Scores(
      chunks.map((c) => tokenize(c.text)),
      qTokens
    );
    const vec = chunks.map((c) => cosine(qVec, c.embedding || embed(c.text)));
    const lex = chunks.map((c) => lexicalScore(question, c.text));
    const bmR = ranks(bm);
    const vecR = ranks(vec);
    const lexR = ranks(lex);
    const intent = intentOf(question);
    const fused = chunks.map((chunk, i) => {
      let score = 1 / (60 + bmR[i]) + 1 / (60 + vecR[i]) + 1.4 / (60 + lexR[i]);
      if (chunk.page_type === intent) score += 0.08;
      if (intent === "pricing" && /\$\d/.test(chunk.text)) score += 0.35;
      if (intent === "pricing" && /pricing/i.test(chunk.url || "")) score += 0.2;
      if (/cookies to help understand/i.test(chunk.text.slice(0, 120))) score -= 0.3;
      score += 0.08 * lex[i];
      return { ...chunk, score };
    });
    fused.sort((a, b) => b.score - a.score);
    let picked = fused.filter((c) => (c.score || 0) >= 0.05);
    if (intent === "pricing") {
      const priced = chunks.filter((c) => /\$\d/.test(c.text));
      const have = new Set(picked.map((c) => c.id));
      for (const extra of priced) {
        if (!have.has(extra.id)) picked.push({ ...extra, score: extra.score || 0.4 });
      }
      picked.sort((a, b) => {
        const ap = /\$\d/.test(a.text) ? 1 : 0;
        const bp = /\$\d/.test(b.text) ? 1 : 0;
        return bp - ap || b.score - a.score;
      });
    }
    return picked.slice(0, k);
  }
  function missingCommercial(question, chunks) {
    const q = question.toLowerCase();
    const corpus = chunks.map((c) => c.text).join("\n").toLowerCase();
    const percents = q.match(/\b\d{1,3}\s*%/g) || [];
    const compact = corpus.replace(/\s+/g, "");
    if (percents.some((p) => !compact.includes(p.replace(/\s+/g, "")))) return true;
    if (/(discount|% off|percent off|cheaper|special deal)/.test(q) && !corpus.includes("discount") && !corpus.includes("%")) {
      return true;
    }
    if (intentOf(question) === "pricing" && !/\$\d/.test(corpus) && !/\b(pricing|price|plan|plans|subscription)\b/.test(corpus)) {
      return true;
    }
    return false;
  }
  function bestSentences(question, chunks, limit = 3) {
    const q = new Set(queryTokens(question));
    const intent = intentOf(question);
    const hints = HINTS[intent] || [];
    const scored = [];
    const seen = new Set();
    for (const chunk of chunks) {
      for (const raw of String(chunk.text || "").split(/(?<=[.!?])\s+/)) {
        const sent = raw.replace(/\s+/g, " ").trim();
        if (sent.length < 24) continue;
        if (/cookies to help|sign up —|is here —|we’d like to use cookies/i.test(sent)) continue;
        const key = sent.toLowerCase();
        if (seen.has(key)) continue;
        seen.add(key);
        const words = new Set(tokenize(sent));
        let overlap = 0;
        for (const t of q) if (words.has(t)) overlap += 1;
        overlap = overlap / Math.max(q.size, 1);
        let score = overlap + lexicalScore(question, sent);
        if ([...q].some((t) => (/\d/.test(t) || t.startsWith("$")) && key.includes(t))) score += 0.4;
        if (overlap > 0 && hints.some((h) => key.includes(h))) score += 0.35;
        if (intent === "pricing" && /\$\d/.test(sent)) score += 1.2;
        const hits = [...q].filter((t) => words.has(t)).length;
        const keep = (hits >= 2 && score >= 0.5) || (intent === "pricing" && /\$\d/.test(sent));
        if (keep) scored.push([score, sent]);
      }
    }
    scored.sort((a, b) => b[0] - a[0]);
    return scored.slice(0, limit).map((x) => x[1]);
  }
  function checkAnswer(answer, chunks) {
    const hits = [];
    const source = chunks.map((c) => c.text).join("\n").toLowerCase();
    const prices = answer.match(/\$\s?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?/g) || [];
    const srcCompact = source.replace(/\s+/g, "");
    for (const p of prices) {
      if (!srcCompact.includes(p.replace(/\s+/g, "").toLowerCase())) hits.push("invented_price:" + p);
    }
    const percents = answer.match(/\b\d{1,3}\s*%/g) || [];
    for (const pct of percents) {
      if (!source.includes(pct.toLowerCase()) && !source.includes(pct.replace(/\s+/g, ""))) {
        hits.push("invented_discount:" + pct);
      }
    }
    if (/\b(hipaa|soc\s?2|iso\s?27001|gdpr)\b/i.test(answer)) {
      const m = answer.match(/\b(hipaa|soc\s?2|iso\s?27001|gdpr)\b/gi) || [];
      for (const token of m) {
        if (!source.includes(token.toLowerCase())) hits.push("unsourced_compliance:" + token);
      }
    }
    if (/\b(worse than|inferior to|rip-off|scam)\b/i.test(answer)) hits.push("competitor_disparagement");
    return hits;
  }
  function matchPin(site, question) {
    const q = new Set(queryTokens(question));
    if (!q.size) return null;
    let best = null;
    let bestScore = 0;
    for (const pin of site.pins || []) {
      if (pin.active === false) continue;
      const p = new Set(queryTokens(pin.question));
      let hit = 0;
      for (const t of q) if (p.has(t)) hit += 1;
      const score = hit / q.size;
      if (score > bestScore) {
        bestScore = score;
        best = pin;
      }
    }
    return bestScore >= 0.55 ? best : null;
  }
  function answer(site, question) {
    if (!site || site.status !== "published") {
      return { error: "Site is not published. Review facts, then publish." };
    }
    const retrieved = retrieve(site, question, 6);
    const intent = intentOf(question);
    const pin = matchPin(site, question);
    let text;
    let pinned = false;
    if (missingCommercial(question, retrieved) && intent !== "pricing") {
      text = REFUSAL;
    } else if (pin) {
      pinned = true;
      text = DISCLOSURE + " " + pin.answer;
    } else {
      const quotes = bestSentences(question, retrieved);
      const prices = (site.facts || [])
        .filter((f) => f.field === "pricing" && f.status !== "rejected")
        .map((f) => (f.value.includes(" — ") ? f.value.split(" — ").slice(1).join(" — ") : f.value));
      const bodyParts = intent === "pricing" ? [...prices.slice(0, 3), ...quotes] : quotes;
      const body = [...new Set(bodyParts)].slice(0, 4).join(" ");
      text = body
        ? `${DISCLOSURE} For ${site.name}, here is what the published pages say. ${body}`
        : REFUSAL;
    }
    const guardHits = checkAnswer(text, retrieved);
    if (guardHits.length) text = REFUSAL;
    const seen = new Set();
    const sources = [];
    for (const c of retrieved) {
      if (c.url && !seen.has(c.url)) {
        seen.add(c.url);
        sources.push({ url: c.url, title: c.title || c.url, score: c.score });
      }
    }
    return {
      answer: text,
      intent,
      pinned,
      guard_hits: guardHits,
      sources,
      retrieved: retrieved.map((c) => ({
        id: c.id,
        url: c.url,
        title: c.title,
        heading: c.heading,
        page_type: c.page_type,
        score: c.score,
        text: String(c.text || "").slice(0, 400),
      })),
      status: guardHits.length ? "PARTIAL" : "SUCCESS",
    };
  }

  global.RAG = {
    DISCLOSURE,
    REFUSAL,
    tokenize,
    classifyPage,
    buildSite,
    hydrate,
    retrieve,
    answer,
    checkAnswer,
    missingCommercial,
  };
})(window);
