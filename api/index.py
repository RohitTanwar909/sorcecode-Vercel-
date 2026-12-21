from flask import Flask, request, jsonify, render_template_string
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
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

def normalize_url(base_url, value):
    if not value:
        return None
    value = value.strip()
    if not value or value.startswith(("javascript:", "mailto:", "tel:", "data:", "blob:", "#")):
        return None
    try:
        return urljoin(base_url, value)
    except Exception:
        return None

def extract_urls(page_url, html):
    soup = BeautifulSoup(html, "html.parser")
    urls = set()
    attributes = [
        ("a", "href"), ("link", "href"), ("script", "src"),
        ("img", "src"), ("video", "src"), ("audio", "src"),
        ("source", "src"), ("iframe", "src"), ("embed", "src"),
        ("object", "data"), ("form", "action"), ("track", "src"),
        ("input", "src"),
    ]
    for tag_name, attribute in attributes:
        for tag in soup.find_all(tag_name):
            value = tag.get(attribute)
            if value:
                found = normalize_url(page_url, value)
                if found and found.startswith(("http://", "https://")):
                    urls.add(found)

    for tag in soup.find_all(attrs={"srcset": True}):
        for item in tag.get("srcset", "").split(","):
            item = item.strip()
            if item:
                found = normalize_url(page_url, item.split()[0])
                if found and found.startswith(("http://", "https://")):
                    urls.add(found)

    for tag in soup.find_all(True):
        for attribute, value in tag.attrs.items():
            if not attribute.startswith("data-") or not isinstance(value, str):
                continue
            found = normalize_url(page_url, value)
            if found and found.startswith(("http://", "https://")):
                urls.add(found)
            for match in re.findall(r'https?://[^\s"\'<>]+', value):
                match = match.rstrip("),]}")
                if match.startswith(("http://", "https://")):
                    urls.add(match)

    for match in re.findall(r'https?://[^\s"\'<>\\]+', html):
        match = match.rstrip("),];}")
        if match.startswith(("http://", "https://")):
            urls.add(match)
    return sorted(urls)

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
        response = requests.get(url, headers=HEADERS, timeout=30, allow_redirects=True)
        response.raise_for_status()
        html = response.text
        urls = extract_urls(response.url, html)
        return jsonify({
            "success": True,
            "requested_url": url,
            "final_url": response.url,
            "status_code": response.status_code,
            "content_type": response.headers.get("content-type", ""),
            "source_size": len(html),
            "count": len(urls),
            "urls": urls
        })
    except requests.exceptions.Timeout:
        return jsonify({"success": False, "error": "Request timed out"}), 504
    except requests.exceptions.RequestException as exc:
        return jsonify({"success": False, "error": str(exc)}), 502
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.get("/health")
def health():
    return jsonify({"status": "ok"})
