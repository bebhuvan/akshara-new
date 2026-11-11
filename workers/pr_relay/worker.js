/**
 * Akshara Stateless Proofreading PR Relay (~150 lines, zero database, zero servers).
 *
 * Accepts a `correction-v2` JSON proposal from the static proofing studio on `akshara.ink`,
 * enforces Origin + per-IP sliding-window rate limits + strict payload bounds, creates branch
 * `proof/<book_id>/p<NNNN>-<hash>` via GitHub REST API, commits `books/<book_id>/proposals/<id>.json`,
 * and opens an atomic Pull Request.
 *
 * Required Cloudflare Worker Secrets:
 *   - GITHUB_APP_OR_PAT_TOKEN (fine-grained token scoped ONLY to `contents:write` + `pull_requests:write` on `akshara-library`)
 *   - GITHUB_REPO             (e.g. "akshara-archive/akshara-library")
 *   - ALLOWED_ORIGIN          (e.g. "https://akshara.ink")
 */

const ALLOWED_OPS = new Set([
  "set_text",
  "set_type",
  "set_cells",
  "split_block",
  "merge_with_next",
  "drop_residue",
]);
const BOOK_SLUG_RE = /^[a-z0-9][a-z0-9-]{1,78}$/;
const SHA256_RE = /^[0-9a-f]{64}$/i;
const MAX_BODY_BYTES = 128 * 1024;
const RATE_WINDOW_MS = 10 * 60 * 1000;
const RATE_MAX_REQUESTS = 12;
const ipRateBuckets = new Map();

export default {
  async fetch(request, env) {
    const allowedOrigin = env.ALLOWED_ORIGIN || "*";
    const reqOrigin = request.headers.get("Origin") || "";
    const cors = {
      "Access-Control-Allow-Origin": allowedOrigin,
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
      Vary: "Origin",
    };
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });
    if (request.method !== "POST") return jsonResp({ error: "Method not allowed" }, 405, cors);

    if (allowedOrigin !== "*" && reqOrigin !== allowedOrigin) {
      return jsonResp({ error: "Forbidden origin" }, 403, cors);
    }

    const clientIp = request.headers.get("CF-Connecting-IP") || "anon";
    if (!checkRateLimit(clientIp)) {
      return jsonResp({ error: "Rate limit exceeded; please wait a few minutes" }, 429, {
        ...cors,
        "Retry-After": "60",
      });
    }

    const contentLength = parseInt(request.headers.get("Content-Length") || "0", 10);
    if (contentLength > MAX_BODY_BYTES) return jsonResp({ error: "Payload exceeds 128 KB limit" }, 413, cors);

    const raw = await request.text();
    if (new TextEncoder().encode(raw).byteLength > MAX_BODY_BYTES) {
      return jsonResp({ error: "Payload exceeds 128 KB limit" }, 413, cors);
    }

    let payload;
    try {
      payload = JSON.parse(raw);
    } catch {
      return jsonResp({ error: "Invalid JSON" }, 400, cors);
    }

    const err = validateProposal(payload);
    if (err) return jsonResp({ error: err }, 422, cors);

    if (!env.GITHUB_APP_OR_PAT_TOKEN) {
      return jsonResp({ error: "Relay token not configured" }, 503, cors);
    }

    const repo = env.GITHUB_REPO || "akshara-archive/akshara-library";
    const baseBranch = env.BASE_BRANCH || "main";
    const digestHex = await shortSha256(raw);
    const signoffsList = Array.isArray(payload.page_signoffs) ? payload.page_signoffs : (payload.page_signoff ? [payload.page_signoff] : []);
    const firstPage = signoffsList[0]?.page_number || payload.corrections?.[0]?.page_number || 1;
    const pageTag = String(firstPage).padStart(4, "0");
    const branchName = `proof/${payload.book_id}/p${pageTag}-${digestHex}`;
    const filePath = `books/${payload.book_id}/proposals/p${pageTag}-${digestHex}.json`;

    const ghHeaders = {
      Authorization: `Bearer ${env.GITHUB_APP_OR_PAT_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "akshara-pr-relay/2.2",
      "Content-Type": "application/json",
    };

    // 1. Resolve base branch HEAD SHA
    const refRes = await fetch(`https://api.github.com/repos/${repo}/git/ref/heads/${baseBranch}`, { headers: ghHeaders });
    if (!refRes.ok) return jsonResp({ error: "Unable to read base branch ref" }, 502, cors);
    const baseSha = (await refRes.json()).object.sha;

    // 2. Create isolated proposal branch
    const createRef = await fetch(`https://api.github.com/repos/${repo}/git/refs`, {
      method: "POST",
      headers: ghHeaders,
      body: JSON.stringify({ ref: `refs/heads/${branchName}`, sha: baseSha }),
    });
    if (!createRef.ok && createRef.status !== 422) {
      return jsonResp({ error: "Unable to create proposal branch" }, 502, cors);
    }

    // 3. Commit validated JSON proposal
    const utf8Bytes = new TextEncoder().encode(JSON.stringify(payload, null, 2) + "\n");
    let binStr = "";
    for (let i = 0; i < utf8Bytes.length; i++) binStr += String.fromCharCode(utf8Bytes[i]);
    const contentB64 = btoa(binStr);
    const putFile = await fetch(`https://api.github.com/repos/${repo}/contents/${filePath}`, {
      method: "PUT",
      headers: ghHeaders,
      body: JSON.stringify({
        message: `proof(${payload.book_id}): leaf ${firstPage} proposal (${digestHex})`,
        content: contentB64,
        branch: branchName,
      }),
    });
    if (!putFile.ok) return jsonResp({ error: "Unable to commit proposal file" }, 502, cors);

    // 4. Open Pull Request for 1-click solo-operator review
    const reviewer = String(payload.reviewer || "community").replace(/[\r\n]/g, " ").slice(0, 60);
    const prRes = await fetch(`https://api.github.com/repos/${repo}/pulls`, {
      method: "POST",
      headers: ghHeaders,
      body: JSON.stringify({
        title: `[Proof] ${payload.book_id} — leaf ${firstPage} (${payload.corrections.length} edit(s), ${signoffsList.length} sign-off(s)) by ${reviewer}`,
        head: branchName,
        base: baseBranch,
        body: `Automated community proofreading proposal for **${payload.book_id}**.\n\n- Amendments: \`${payload.corrections.length}\`\n- Leaf sign-offs: \`${signoffsList.length}\`\n- Contributor: \`${reviewer}\``,
      }),
    });
    if (!prRes.ok) return jsonResp({ error: "Unable to open Pull Request" }, 502, cors);
    const prJson = await prRes.json();
    return jsonResp({ ok: true, pr_url: prJson.html_url, branch: branchName }, 201, cors);
  },
};

function checkRateLimit(ip) {
  const now = Date.now();
  if (ipRateBuckets.size > 2000) {
    for (const [k, tsList] of ipRateBuckets.entries()) {
      if (!tsList.length || now - tsList[tsList.length - 1] > RATE_WINDOW_MS) ipRateBuckets.delete(k);
    }
  }
  const recent = (ipRateBuckets.get(ip) || []).filter((t) => now - t < RATE_WINDOW_MS);
  if (recent.length >= RATE_MAX_REQUESTS) {
    ipRateBuckets.set(ip, recent);
    return false;
  }
  recent.push(now);
  ipRateBuckets.set(ip, recent);
  return true;
}

const ALLOWED_SIGNOFF_STATUS = new Set(["p1_proofed", "verified", "needs_review"]);

function validateProposal(p) {
  if (!p || p.version !== "correction-v2") return "Unsupported schema version";
  if (!BOOK_SLUG_RE.test(String(p.book_id || ""))) return "Invalid book_id";
  if (!Array.isArray(p.corrections)) return "corrections must be an array";
  const hasSignoffs = Boolean(p.page_signoff) || (Array.isArray(p.page_signoffs) && p.page_signoffs.length > 0);
  if (p.corrections.length === 0 && !hasSignoffs) return "Empty proposal";
  if (p.corrections.length > 200) return "Too many corrections in single proposal";
  for (const c of p.corrections) {
    if (!c || typeof c !== "object") return "Invalid correction entry";
    if (!ALLOWED_OPS.has(c.op)) return `Disallowed op: ${c.op}`;
    if (!Number.isInteger(c.page_number) || c.page_number < 1 || c.page_number > 10000) return "Invalid page_number";
    if (c.anchor_text && String(c.anchor_text).length > 500) return "anchor_text too long";
    if (c.replacement_tagged_text && String(c.replacement_tagged_text).length > 32000) return "replacement_tagged_text too long";
    if (c.op === "set_cells") {
      if (!Array.isArray(c.replacement_cells) || c.replacement_cells.length === 0 || c.replacement_cells.length > 64) {
        return "Invalid replacement_cells";
      }
    }
  }
  const allSignoffs = [];
  if (p.page_signoff) allSignoffs.push(p.page_signoff);
  if (Array.isArray(p.page_signoffs)) {
    if (p.page_signoffs.length > 500) return "Too many page_signoffs in single proposal";
    allSignoffs.push(...p.page_signoffs);
  }
  for (const s of allSignoffs) {
    if (!s || typeof s !== "object") return "Invalid signoff entry";
    if (!Number.isInteger(s.page_number) || s.page_number < 1 || s.page_number > 10000) return "Invalid signoff page_number";
    if (s.status && !ALLOWED_SIGNOFF_STATUS.has(String(s.status))) return "Invalid signoff status";
    if (s.source_page_sha256 && !SHA256_RE.test(String(s.source_page_sha256))) return "Invalid source_page_sha256";
  }
  return null;
}

async function shortSha256(str) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(str));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 10);
}

function jsonResp(obj, status, cors) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { ...cors, "Content-Type": "application/json" },
  });
}
