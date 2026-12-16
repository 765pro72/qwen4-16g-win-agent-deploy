import base64
import html
import json
import re
import sys
import urllib.parse
import urllib.request


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _decode_bing_url(href: str) -> str:
    if "bing.com/ck/a" in href:
        try:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            u = (qs.get("u") or [""])[0]
            if u.startswith("a1"):
                payload = u[2:]
                payload += "=" * (-len(payload) % 4)
                decoded = base64.urlsafe_b64decode(payload).decode("utf-8", errors="ignore").strip()
                if decoded.startswith(("http://", "https://")):
                    return decoded
        except Exception:
            pass
    return href


def _strip_tags(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw)
    txt = html.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def _search_bing(query: str, max_results: int) -> list[dict]:
    url = f"https://cn.bing.com/search?q={urllib.parse.quote(query)}&count=10"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        page = r.read().decode("utf-8", errors="replace")

    results = []
    for block in re.findall(r'<li class="b_algo"[^>]*>(.*?)</li>', page, re.S):
        m_link = re.search(r"<h2[^>]*>\s*<a[^>]+href=\"([^\"]+)\"[^>]*>(.*?)</a>", block, re.S)
        if not m_link:
            continue
        href = _decode_bing_url(html.unescape(m_link.group(1)).strip())
        title = _strip_tags(m_link.group(2))
        m_snip = re.search(r'<div class="b_caption"[^>]*>(.*?)</div>', block, re.S)
        if not m_snip:
            m_snip = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        snippet = _strip_tags(m_snip.group(1)) if m_snip else ""
        if title and href.startswith(("http://", "https://")):
            results.append({"title": title, "url": href, "snippet": snippet})
            if len(results) >= max_results:
                break
    return results


def _search_ddg(query: str, max_results: int) -> list[dict]:
    url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query)}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        page = r.read().decode("utf-8", errors="replace")

    results = []
    links = re.findall(
        r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
        page,
        re.S,
    )
    snippets = re.findall(
        r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>',
        page,
        re.S,
    )
    for i, (href, raw_title) in enumerate(links):
        href = html.unescape(href).strip()
        if "uddg=" in href:
            parsed = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            if "uddg" in parsed:
                href = parsed["uddg"][0]
        title = _strip_tags(raw_title)
        snippet = _strip_tags(snippets[i]) if i < len(snippets) else ""
        if title and href.startswith(("http://", "https://")):
            results.append({"title": title, "url": href, "snippet": snippet})
            if len(results) >= max_results:
                break
    return results


def tool_web_search(query: str, max_results: int = 5) -> str:
    query = (query or "").strip()
    if not query:
        raise ValueError("query must not be empty")
    max_results = max(1, min(10, int(max_results or 5)))

    items = []
    err_msgs = []
    try:
        items = _search_bing(query, max_results)
    except Exception as e:
        err_msgs.append(f"Bing error: {e}")

    if not items:
        try:
            items = _search_ddg(query, max_results)
        except Exception as e:
            err_msgs.append(f"DuckDuckGo error: {e}")

    if not items:
        detail = "; ".join(err_msgs) if err_msgs else "no results matched"
        return f"No search results found for `{query}` ({detail})."

    lines = []
    for idx, it in enumerate(items, 1):
        lines.append(f"{idx}. **{it['title']}**\n   {it['url']}\n   {it['snippet']}")
    return "\n\n".join(lines)


def tool_fetch_webpage(url: str, max_chars: int = 12000) -> str:
    url = (url or "").strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("url must start with http:// or https://")
    max_chars = max(500, min(50000, int(max_chars or 12000)))

    text = ""
    try:
        jina_url = f"https://r.jina.ai/{url}"
        req = urllib.request.Request(jina_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            text = r.read().decode("utf-8", errors="replace").strip()
    except Exception:
        text = ""

    if not text:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode("utf-8", errors="replace")
        raw = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
        text = _strip_tags(raw)

    if len(text) > max_chars:
        text = text[:max_chars] + "\n\n...[truncated]"
    return text


TOOLS = [
    {
        "name": "web_search",
        "description": "Search the web (Bing CN with DuckDuckGo fallback) and return titles, URLs, and snippets.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query string"},
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of results (1-10, default 5)",
                    "default": 5,
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "fetch_webpage",
        "description": "Fetch a webpage as clean Markdown/text for reading documentation, issues, or articles.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "http:// or https:// URL to fetch"},
                "max_chars": {
                    "type": "integer",
                    "description": "Maximum characters to return (default 12000)",
                    "default": 12000,
                },
            },
            "required": ["url"],
        },
    },
]


def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req_id = None
        try:
            msg = json.loads(line)
            req_id = msg.get("id")
            method = msg.get("method", "")
            params = msg.get("params") or {}

            if method == "notifications/initialized" or req_id is None:
                continue

            if method == "initialize":
                proto = params.get("protocolVersion") or "2024-11-05"
                _send({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": proto,
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "web-tools-mcp", "version": "1.0.0"},
                    },
                })
            elif method == "ping":
                _send({"jsonrpc": "2.0", "id": req_id, "result": {}})
            elif method == "tools/list":
                _send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
            elif method == "tools/call":
                name = params.get("name")
                args = params.get("arguments") or {}
                try:
                    if name == "web_search":
                        out = tool_web_search(args.get("query", ""), args.get("max_results", 5))
                    elif name == "fetch_webpage":
                        out = tool_fetch_webpage(args.get("url", ""), args.get("max_chars", 12000))
                    else:
                        _send({
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                        })
                        continue
                    _send({
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"content": [{"type": "text", "text": out}], "isError": False},
                    })
                except Exception as exc:
                    _send({
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
                    })
            else:
                _send({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                })
        except Exception as exc:
            sys.stderr.write(f"[web-tools-mcp] error: {exc}\n")
            sys.stderr.flush()
            if req_id is not None:
                _send({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32603, "message": str(exc)},
                })


if __name__ == "__main__":
    main()
