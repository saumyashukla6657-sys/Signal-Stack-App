import hashlib
import io
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
import httpx
import trafilatura
from bs4 import BeautifulSoup
import pandas as pd
from pypdf import PdfReader

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}

def is_allowed_by_robots(url: str) -> bool:
    try:
        parsed = urlparse(url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        rp = RobotFileParser()
        rp.set_url(robots_url)
        rp.read()
        return rp.can_fetch("*", url)
    except Exception:
        return True

def compute_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()

def fetch_clean_content(url: str) -> dict:
    if not url.startswith("http"):
        url = "https://" + url

    if not is_allowed_by_robots(url):
        return {"status": "blocked_by_robots", "text": "", "hash": "", "url": url}

    try:
        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            resp = client.get(url, headers=HEADERS)
            if resp.status_code != 200:
                return {"status": f"http_{resp.status_code}", "text": "", "hash": "", "url": url}

            extracted = trafilatura.extract(resp.text, include_links=False, include_comments=True)
            if not extracted or len(extracted.strip()) < 100:
                soup = BeautifulSoup(resp.text, "html.parser")
                for tag in soup(["script", "style", "noscript"]):
                    tag.decompose()
                extracted = " ".join(soup.get_text(separator=" ").split())

            if not extracted:
                return {"status": "empty_content", "text": "", "hash": "", "url": url}

            clean_text = extracted[:8000]
            return {
                "status": "ok",
                "text": clean_text,
                "hash": compute_hash(clean_text),
                "url": str(resp.url)
            }
    except Exception as e:
        return {"status": f"error: {str(e)}", "text": "", "hash": "", "url": url}

def parse_uploaded_file(filename: str, file_bytes: bytes) -> str:
    lower = filename.lower()
    try:
        if lower.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(file_bytes))
            return df.head(100).to_string()
        elif lower.endswith((".xlsx", ".xls")):
            df = pd.read_excel(io.BytesIO(file_bytes))
            return df.head(100).to_string()
        elif lower.endswith(".pdf"):
            reader = PdfReader(io.BytesIO(file_bytes))
            pages = [page.extract_text() or "" for page in reader.pages[:15]]
            return "\n".join(pages)[:10000]
        else:
            return file_bytes.decode("utf-8", errors="ignore")[:10000]
    except Exception as e:
        return f"Error parsing file {filename}: {str(e)}"