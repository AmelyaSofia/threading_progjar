from flask import Flask, render_template, request
import requests
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import time
import urllib.parse
import re
from markupsafe import Markup
import json
from datetime import datetime, timedelta
import random

app = Flask(__name__)

@app.template_filter("highlight")
def highlight(text, keyword):
    if not keyword:
        return text
    pattern = re.compile(re.escape(keyword), re.IGNORECASE)
    highlighted = pattern.sub(
        lambda m: f"<mark style='background-color:#fff58a;'>{m.group(0)}</mark>", text
    )
    return Markup(highlighted)

@app.template_filter("format_date")
def format_date(date_str):
    if not date_str:
        return ""
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S")
        return dt.strftime("%d %b %Y")
    except:
        return date_str

OUTPUT_DIR = Path("templates/html")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
}

def fetch_page(url, timeout=10):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        resp.raise_for_status()
        return resp.text
    except Exception as e:
        print(f"Error fetch {url}: {e}")
        return None

def parse_article_from_html(url, html):
    soup = BeautifulSoup(html, "html.parser")

    title = None
    if soup.find("h1"):
        title = soup.find("h1").get_text(strip=True)
    if not title:
        meta_title = soup.find("meta", property="og:title") or soup.find("meta", attrs={"name": "title"})
        if meta_title and meta_title.get("content"):
            title = meta_title["content"].strip()
    if not title and soup.title:
        title = soup.title.get_text(strip=True)

    author = None
    author_selectors = [
        {"name": "meta", "attrs": {"name": "author"}},
        {"name": "span", "class_": lambda v: v and "author" in str(v).lower()},
        {"name": "div", "class_": lambda v: v and ("author" in str(v).lower() or "penulis" in str(v).lower())},
        {"name": "a", "class_": lambda v: v and "author" in str(v).lower()}
    ]
    
    for sel in author_selectors:
        try:
            if sel["name"] == "meta":
                tag = soup.find("meta", attrs={"name": "author"})
                if tag and tag.get("content"):
                    author = tag["content"].strip()
                    break
            else:
                tag = soup.find(sel["name"], class_=sel["class_"])
                if tag:
                    author = tag.get_text(strip=True)
                    if author and len(author) < 50:  # Avoid long texts
                        break
        except Exception:
            continue

    date_published = None
    date_selectors = [
        {"name": "meta", "attrs": {"property": "article:published_time"}},
        {"name": "meta", "attrs": {"name": "publish_date"}},
        {"name": "meta", "attrs": {"name": "date"}},
        {"name": "time", "attrs": {}},
        {"name": "span", "class_": lambda v: v and "date" in str(v).lower()}
    ]
    
    for sel in date_selectors:
        try:
            if sel["name"] == "meta":
                tag = soup.find("meta", sel["attrs"])
                if tag and tag.get("content"):
                    date_published = tag["content"].strip()
                    break
            else:
                tag = soup.find(sel["name"], **sel.get("attrs", {}))
                if tag and (tag.get("datetime") or tag.get_text(strip=True)):
                    date_published = tag.get("datetime") or tag.get_text(strip=True)
                    break
        except Exception:
            continue

    image = None
    meta_img = soup.find("meta", property="og:image")
    if meta_img and meta_img.get("content"):
        image = meta_img["content"].strip()
    else:
        first_img = soup.find("img")
        if first_img and first_img.get("src"):
            image = first_img["src"]

    paragraphs = soup.find_all("p")
    text_parts = []
    for p in paragraphs[:8]: 
        t = p.get_text(strip=True)
        if t and len(t) > 20:  
            text_parts.append(t)
    excerpt = " ".join(text_parts).strip() if text_parts else None

    return {
        "title": title, 
        "author": author, 
        "image": image, 
        "excerpt": excerpt,
        "date_published": date_published
    }


def is_recent_article(date_str):
    """Cek apakah artikel diterbitkan dalam 1 minggu terakhir"""
    if not date_str:
        return False
    
    try:
        formats_to_try = [
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d",
            "%d/%m/%Y %H:%M",
            "%b %d, %Y"
        ]
        
        article_date = None
        for fmt in formats_to_try:
            try:
                article_date = datetime.strptime(date_str[:19], fmt)
                break
            except:
                continue
        
        if not article_date:
            return True
            
        one_week_ago = datetime.now() - timedelta(days=7)
        return article_date >= one_week_ago
        
    except Exception:
        return True  

def get_random_recent_news():
    """Mengambil berita random yang masih baru (dalam 1 minggu)"""
    print("Mengambil berita random terbaru...")
    articles = []
    
    categories = [
        "nasional", "politik", "ekonomi", "teknologi", "olahraga", 
        "hiburan", "kesehatan", "pendidikan", "bisnis", "internasional"
    ]
    
    news_sources = [
        {
            "name": "Kompas",
            "url": "https://www.kompas.com/",
            "selectors": [".headline__title a", ".article__link", "a[href*='/read/']", ".latest__title a"]
        },
        {
            "name": "Detik", 
            "url": "https://www.detik.com/",
            "selectors": [".media__link", ".list-content__link", "article a", "a[href*='detik.com/']"]
        },
        {
            "name": "CNN Indonesia",
            "url": "https://www.cnnindonesia.com/",
            "selectors": [".text-cnn_red", "article a", "a[href*='/nasional/']", "a[href*='/ekonomi/']"]
        },
        {
            "name": "Kompas Tekno",
            "url": "https://tekno.kompas.com/",
            "selectors": [".article__link", ".latest__link", "a[href*='/read/']"]
        },
        {
            "name": "Detik Finance", 
            "url": "https://finance.detik.com/",
            "selectors": [".media__link", "article a", "a[href*='finance.detik.com']"]
        }
    ]
    
    def fetch_random_articles(source):
        try:
            print(f"🔍 Mencari artikel dari {source['name']}...")
            html = fetch_page(source["url"])
            if not html:
                print(f"❌ Gagal fetch HTML dari {source['name']}")
                return []
                
            soup = BeautifulSoup(html, "html.parser")
            source_articles = []
            
            for selector in source["selectors"]:
                links = soup.select(selector)
                print(f"   Selector '{selector}' menemukan {len(links)} link di {source['name']}")
                
                for link in links[:15]:
                    if link.get("href"):
                        article_url = link["href"]
                        if not article_url.startswith(('http://', 'https://')):
                            article_url = urllib.parse.urljoin(source["url"], article_url)

                        if article_url not in [a["link"] for a in articles]:
                            title = link.get_text(strip=True)
                            if title and len(title) > 15:
                                source_articles.append({
                                    "title": title,
                                    "link": article_url,
                                    "source": source["name"],
                                    "is_random": True
                                })
            
            print(f"✅ {source['name']}: {len(source_articles)} artikel ditemukan")
            return source_articles[:8]
            
        except Exception as e:
            print(f"❌ Error di {source['name']}: {e}")
            return []
    
    
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(fetch_random_articles, source) for source in news_sources]
        for future in as_completed(futures):
            try:
                articles.extend(future.result(timeout=15))
            except Exception as e:
                print(f"❌ Error in future: {e}")
    
    random.shuffle(articles)
    
    detailed_articles = []
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {executor.submit(fetch_article_full_detail, article, ""): article for article in articles[:20]}
        for future in as_completed(futures):
            try:
                result = future.result(timeout=10)
                if result:
                    if is_recent_article(result.get("date_published")):
                        result["is_random"] = True
                        detailed_articles.append(result)
            except Exception as e:
                print(f"❌ Error fetching article detail: {e}")
    
    random.shuffle(detailed_articles)
    print(f"📊 Total random recent articles ready: {len(detailed_articles)}")
    return detailed_articles[:15]  

def search_google_news(keyword, max_results=30):
    """Search via Google News (fallback)"""
    articles = []
    search_url = f"https://news.google.com/search?q={urllib.parse.quote(keyword)}+site%3Akompas.com%7Csite%3Adetik.com%7Csite%3Acnnindonesia.com%7Csite%3Atempo.co%7Csite%3Aliputan6.com&hl=id&gl=ID&ceid=ID%3Aid"
    
    html = fetch_page(search_url)
    if not html:
        return articles
        
    soup = BeautifulSoup(html, "html.parser")
    
    for article in soup.select("article, .DY5T1d, .JtKRv"):
        link = article.find("a", href=True)
        if link:
            # Google News links are relative
            article_url = urllib.parse.urljoin("https://news.google.com/", link["href"])
            title = link.get_text(strip=True)
            
            if title and title not in [a["title"] for a in articles]:
                # Try to extract source from the article
                source_elem = article.find("span", string=re.compile(r"(Kompas|Detik|CNN|Tempo|Liputan6)"))
                source = source_elem.get_text(strip=True) if source_elem else "Google News"
                
                articles.append({
                    "title": title,
                    "link": article_url,
                    "source": source
                })
    
    return articles[:max_results]

def search_kompas(keyword, max_pages=3):
    """Search berita Kompas"""
    articles = []
    for page in range(1, max_pages + 1):
        search_url = f"https://search.kompas.com/search/?q={urllib.parse.quote(keyword)}&page={page}"
        html = fetch_page(search_url)
        if not html:
            continue
            
        soup = BeautifulSoup(html, "html.parser")

        for article in soup.select(".headline__title a, .article__link, a[href*='/read/'], .latest__title a"):
            if article.get("href"):
                article_url = urllib.parse.urljoin("https://www.kompas.com/", article["href"])
                if article_url not in [a["link"] for a in articles]:
                    title = article.get_text(strip=True)
                    if title and len(title) > 20:
                        articles.append({
                            "title": title,
                            "link": article_url,
                            "source": "Kompas"
                        })
        
        if not soup.select(".headline__title a, .article__link, a[href*='/read/']"):
            break
    
    return articles[:25]

def search_detik(keyword, max_pages=3):
    """Search berita Detik"""
    articles = []
    for page in range(1, max_pages + 1):
        search_url = f"https://www.detik.com/search/searchnews?query={urllib.parse.quote(keyword)}&page={page}"
        html = fetch_page(search_url)
        if not html:
            continue
            
        soup = BeautifulSoup(html, "html.parser")
        
        # Gunakan selector yang sama dengan news_sources
        for article in soup.select(".media__link, .list-content__link, article a, a[href*='detik.com/']"):
            if article.get("href") and "detik.com" in article["href"]:
                article_url = article["href"]
                if article_url not in [a["link"] for a in articles]:
                    title = article.get_text(strip=True)
                    if title and len(title) > 20:
                        articles.append({
                            "title": title,
                            "link": article_url,
                            "source": "Detik"
                        })
        
        if not soup.select(".media__link, .list-content__link, article a"):
            break
    
    return articles[:25]

def search_cnn_indonesia(keyword, max_pages=3):
    """Search berita CNN Indonesia"""
    articles = []
    for page in range(1, max_pages + 1):
        search_url = f"https://www.cnnindonesia.com/search/?query={urllib.parse.quote(keyword)}&page={page}"
        html = fetch_page(search_url)
        if not html:
            continue
            
        soup = BeautifulSoup(html, "html.parser")
        
        # Gunakan selector yang sama dengan news_sources
        for article in soup.select(".text-cnn_red, article a, a[href*='/nasional/'], a[href*='/ekonomi/']"):
            if article.get("href") and "cnnindonesia.com" in article["href"]:
                article_url = article["href"]
                if article_url not in [a["link"] for a in articles]:
                    title = article.get_text(strip=True)
                    if title and len(title) > 20:
                        articles.append({
                            "title": title,
                            "link": article_url,
                            "source": "CNN Indonesia"
                        })
        
        if not soup.select(".text-cnn_red, article a, a[href*='/nasional/']"):
            break
    
    return articles[:25]

def search_kompas_tekno(keyword, max_pages=2):
    """Search berita Kompas Tekno"""
    articles = []
    for page in range(1, max_pages + 1):
        search_url = f"https://tekno.kompas.com/search/{urllib.parse.quote(keyword)}/{page}"
        html = fetch_page(search_url)
        if not html:
            continue
            
        soup = BeautifulSoup(html, "html.parser")

        for article in soup.select(".article__link, .latest__link, a[href*='/read/']"):
            if article.get("href"):
                article_url = urllib.parse.urljoin("https://tekno.kompas.com/", article["href"])
                if article_url not in [a["link"] for a in articles]:
                    title = article.get_text(strip=True)
                    if title and len(title) > 20:
                        articles.append({
                            "title": title,
                            "link": article_url,
                            "source": "Kompas Tekno"
                        })
    
    return articles[:20]

def search_detik_finance(keyword, max_pages=2):
    """Search berita Detik Finance"""
    articles = []
    for page in range(1, max_pages + 1):
        search_url = f"https://www.detik.com/search/searchall?query={urllib.parse.quote(keyword)}&siteid=3&page={page}"
        html = fetch_page(search_url)
        if not html:
            continue
            
        soup = BeautifulSoup(html, "html.parser")

        for article in soup.select(".media__link, article a, a[href*='finance.detik.com']"):
            if article.get("href") and "finance.detik.com" in article["href"]:
                article_url = article["href"]
                if article_url not in [a["link"] for a in articles]:
                    title = article.get_text(strip=True)
                    if title and len(title) > 20:
                        articles.append({
                            "title": title,
                            "link": article_url,
                            "source": "Detik Finance"
                        })
    
    return articles[:20]


def fetch_article_full_detail(article_info, keyword):
    url = article_info["link"]
    print(f"⏳ Scraping artikel: {url}")  

    html = fetch_page(url)
    if not html:
        print(f"❌ Gagal fetch: {url}")
        return None

    parsed = parse_article_from_html(url, html)
    title = parsed.get("title") or article_info.get("title", "")
    excerpt = parsed.get("excerpt") or ""
    date_published = parsed.get("date_published") or article_info.get("date_search")

    print(f"✅ Selesai scrape: {title[:50]}...")  

    return {
        "title": title,
        "link": url,
        "author": parsed.get("author"),
        "image": parsed.get("image"),
        "excerpt": excerpt,
        "date_published": date_published,
        "source": article_info.get("source", "Unknown"),
        "matches_keyword": bool(keyword and (
            keyword.lower() in title.lower() or 
            keyword.lower() in (excerpt or "").lower()
        ))
    }

def fetch_articles_single_thread(articles, keyword):
    detailed_articles = []
    for article in articles:
        result = fetch_article_full_detail(article, keyword)
        if result:
            detailed_articles.append(result)
    return detailed_articles

def fetch_articles_multi_thread(articles, keyword, max_workers=10):
    detailed_articles = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(fetch_article_full_detail, article, keyword): article for article in articles}
        for future in as_completed(futures):
            result = future.result()
            if result:
                detailed_articles.append(result)
    return detailed_articles

@app.route("/", methods=["GET", "POST"])
def index():
    articles = []
    keyword = ""
    search_time = ""
    total_results = 0
    comparison = None
    show_random_news = False

    if request.method == "POST":
        keyword = request.form.get("keyword", "").strip()
        if keyword:
            print(f"🔍 Memulai pencarian berita untuk keyword: '{keyword}'")
            start_time = time.time()
            
            all_articles = []

            with ThreadPoolExecutor(max_workers=6) as executor:
                futures = [
                    executor.submit(search_kompas, keyword),
                    executor.submit(search_detik, keyword),
                    executor.submit(search_cnn_indonesia, keyword),
                    #executor.submit(search_kompas_tekno, keyword),
                    executor.submit(search_detik_finance, keyword),
                    executor.submit(search_google_news, keyword)
                ]

                source_names = [
                    "Kompas", "Detik", "CNN Indonesia", "Detik Finance", "Google News"
                ]

                for i, future in enumerate(as_completed(futures)):
                    source_name = source_names[i]
                    try:
                        res = future.result(timeout=20)
                        print(f"✅ {source_name}: {len(res)} artikel ditemukan")
                        all_articles.extend(res)
                    except Exception as e:
                        print(f"❌ Error fetching {source_name}: {e}")
     
            seen_urls = set()
            unique_articles = []
            for a in all_articles:
                if a["link"] not in seen_urls:
                    seen_urls.add(a["link"])
                    unique_articles.append(a)

            print(f"📊 Total unique articles found: {len(unique_articles)}")

            start_multi = time.time()
            detailed_articles = []
            with ThreadPoolExecutor(max_workers=8) as executor:
                future_to_article = {
                    executor.submit(fetch_article_full_detail, article, keyword): article 
                    for article in unique_articles[:40]
                }
                
                for future in as_completed(future_to_article):
                    try:
                        result = future.result(timeout=15)
                        if result:
                            detailed_articles.append(result)
                    except Exception as e:
                        print(f"❌ Error fetching article detail: {e}")
            
            articles = detailed_articles
            elapsed_multi = time.time() - start_multi
            
            search_time = f"{elapsed_multi:.2f} detik"
            total_results = len(articles)

            source_stats = {}
            for article in articles:
                source = article.get("source", "Unknown")
                source_stats[source] = source_stats.get(source, 0) + 1
            
            print(f"📈 Statistik sumber berhasil di-scrape: {source_stats}")
            
    else:
        articles = get_random_recent_news()
        total_results = len(articles)
        show_random_news = True
        print("🏠 Menampilkan berita terbaru (homepage)")

    return render_template(
        "index.html",
        articles=articles,
        keyword=keyword,
        search_time=search_time,
        total_results=total_results,
        comparison=comparison,
        show_random_news=show_random_news
    )

if __name__ == "__main__":
    app.run(debug=True)