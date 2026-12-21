from flask import Flask, request, jsonify, render_template_string
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlsplit
from html import unescape
import re

app = Flask(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/154.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

URL_ATTRIBUTES = {
    "href", "src", "action", "formaction", "poster", "data", "cite",
    "background", "longdesc", "manifest", "profile", "usemap",
    "xlink:href", "icon", "codebase", "archive", "classid",
    "itemid", "ping"
}
SKIP_PREFIXES = ("javascript:", "mailto:", "tel:", "data:", "blob:", "about:", "#")
ABSOLUTE_URL_RE = re.compile(r"""https?://[^\s"'<>\\]+""", re.IGNORECASE)
CSS_URL_RE = re.compile(r"""url\(\s*(['"]?)(.*?)\1\s*\)""", re.IGNORECASE | re.DOTALL)

def clean_candidate(value):
    value = unescape(str(value)).strip().strip("\"'")
    value = value.replace(r"\/", "/")
    value = re.sub(r"\\u002[fF]", "/", value)
    value = re.sub(r"\\x2[fF]", "/", value)
    return value.strip().rstrip(".,;:!?)\]}")

def add_url(found, base_url, candidate):
    candidate = clean_candidate(candidate)
    if not candidate or candidate.lower().startswith(SKIP_PREFIXES):
        return
    try:
        resolved = urljoin(base_url, candidate)
        parsed = urlsplit(resolved)
        if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
            found.add(resolved)
    except (TypeError, ValueError):
        pass

def extract_urls(page_url, html):
    soup = BeautifulSoup(html or "", "html.parser")
    found = set()

    # Respect a document-level <base href> when resolving relative URLs.
    base_url = page_url
    base_tag = soup.find("base", href=True)
    if base_tag:
        try:
            base_url = urljoin(page_url, base_tag.get("href", ""))
        except Exception:
            pass

    # Scan every element, not just a fixed list of tag names.
    for tag in soup.find_all(True):
        for attr, raw_value in tag.attrs.items():
            attr = str(attr).lower()
            values = raw_value if isinstance(raw_value, list) else [raw_value]

            for raw in values:
                if not isinstance(raw, str):
                    continue
                value = raw.strip()
                if not value:
                    continue

                # URL-bearing attributes on any HTML/SVG element.
                if attr in URL_ATTRIBUTES or attr.startswith("data-"):
                    add_url(found, base_url, value)

                # Responsive image/video source lists.
                if attr in ("srcset", "imagesrcset"):
                    for item in value.split(","):
                        candidate = item.strip().split()
                        if candidate:
                            add_url(found, base_url, candidate[0])

                # URLs inside inline CSS.
                if attr == "style":
                    for match in CSS_URL_RE.findall(value):
                        add_url(found, base_url, match[1])

                # Absolute URLs embedded in any attribute value.
                for match in ABSOLUTE_URL_RE.findall(value):
                    add_url(found, base_url, match)

        # Open Graph, Twitter and other metadata often store URLs in content.
        if tag.name.lower() == "meta":
            key = (tag.get("property") or tag.get("name") or "").lower()
            if any(part in key for part in ("image", "url", "video", "audio")):
                content = tag.get("content")
                if content:
                    add_url(found, base_url, content)

    # Scan raw HTML/JavaScript/CSS for absolute URLs and CSS url(...) values.
    source = unescape(html or "").replace(r"\/", "/")
    source = re.sub(r"\\u002[fF]", "/", source)
    source = re.sub(r"\\x2[fF]", "/", source)

    for match in ABSOLUTE_URL_RE.findall(source):
        add_url(found, base_url, match)

    for match in CSS_URL_RE.findall(source):
        add_url(found, base_url, match[1])

    return sorted(found)

@app.get("/")
def home():
    return render_template_string("""
<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>URL Extractor API</title>
<style>
body{font-family:Arial,sans-serif;max-width:900px;margin:50px auto;padding:20px}
input{box-sizing:border-box;width:75%;padding:12px;font-size:16px}
button{padding:12px 20px;font-size:16px;cursor:pointer}
pre{background:#f4f4f4;padding:20px;overflow-x:auto;white-space:pre-wrap;word-break:break-word}
@media(max-width:600px){input{width:100%;margin-bottom:10px}button{width:100%}}
</style></head><body>
<h1>URL Extractor</h1>
<p>Enter a webpage URL and extract URLs found inside its HTML source.</p>
<input id="url" type="url" placeholder="https://example.com/page">
<button onclick="extractUrls()">Extract</button>
<h2>Result</h2><pre id="result">Waiting...</pre>
<script>
async function extractUrls(){
 const url=document.getElementById("url").value.trim();
 if(!url){alert("Enter a URL");return;}
 document.getElementById("result").textContent="Extracting...";
 try{
  const response=await fetch("/api/extract?url="+encodeURIComponent(url));
  const data=await response.json();
  document.getElementById("result").textContent=JSON.stringify(data,null,2);
 }catch(error){document.getElementById("result").textContent="Error: "+error.message;}
}
</script></body></html>
""")

@app.get("/api/extract")
def api_extract():
    url = request.args.get("url", "").strip()
    if not url:
        return jsonify({"success": False, "error": "Missing url parameter"}), 400
    if not url.startswith(("http://", "https://")):
        return jsonify({"success": False, "error": "URL must start with http:// or https://"}), 400
    try:
        # Use the known-working extractor as the fetch backend. It receives
        # the target URL and returns the complete extraction JSON.
        upstream = requests.get(
            "http://supabase-sorce-qdlqy0-838649-80-225-241-163.sslip.io/api/extract",
            params={"url": url},
            headers=HEADERS,
            timeout=65
        )
        try:
            payload = upstream.json()
        except ValueError:
            return jsonify({
                "success": False,
                "error": "Extractor backend returned invalid JSON",
                "backend_status": upstream.status_code
            }), 502

        if not upstream.ok:
            return jsonify(payload), upstream.status_code if upstream.status_code < 500 else 502
        return jsonify(payload), upstream.status_code
    except requests.exceptions.Timeout:
        return jsonify({"success": False, "error": "Extractor backend timed out"}), 504
    except requests.exceptions.RequestException as exc:
        return jsonify({"success": False, "error": f"Extractor backend request failed: {exc}"}), 502
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.get("/health")
def health():
    return jsonify({"status": "ok"})
