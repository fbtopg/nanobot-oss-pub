#!/usr/bin/env python3
"""
Web search and fetch tools.

This module provides tools for:
- Web search via search engines
- Fetching and extracting content from URLs
- Content processing and formatting
"""

import asyncio
import json
import re
import urllib.parse
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Union

from .base import Tool, ToolResult, tool


# Constants
MAX_FETCH_SIZE = 5 * 1024 * 1024  # 5MB max fetch
MAX_SEARCH_RESULTS = 10
DEFAULT_TIMEOUT = 30  # seconds
USER_AGENT = "Mozilla/5.0 (compatible; Nanobot/1.0; +https://github.com/nanobot)"


@dataclass
class SearchResult:
    """Represents a web search result."""
    title: str
    url: str
    snippet: str
    source: str = ""
    
    def to_dict(self) -> Dict[str, str]:
        return {
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "source": self.source,
        }


class WebSearchEngine:
    """Base class for web search engines."""
    
    name: str = ""
    
    async def search(
        self,
        query: str,
        count: int = 10,
        **kwargs
    ) -> List[SearchResult]:
        """Execute a search query."""
        raise NotImplementedError


class DuckDuckGoSearch(WebSearchEngine):
    """DuckDuckGo search engine."""
    
    name = "duckduckgo"
    
    async def search(
        self,
        query: str,
        count: int = 10,
        **kwargs
    ) -> List[SearchResult]:
        """Search using DuckDuckGo."""
        try:
            results = []
            
            # Try to use duckduckgo-search library if available
            try:
                from duckduckgo_search import DDGS
                
                with DDGS() as ddgs:
                    for r in ddgs.text(query, max_results=min(count, MAX_SEARCH_RESULTS)):
                        results.append(SearchResult(
                            title=r.get("title", ""),
                            url=r.get("href", ""),
                            snippet=r.get("body", ""),
                            source="duckduckgo",
                        ))
                        if len(results) >= count:
                            break
                            
            except ImportError:
                # Fallback: return empty results with message
                pass
            
            return results[:count]
            
        except Exception as e:
            return []


class GoogleSearch(WebSearchEngine):
    """Google Custom Search (requires API key)."""
    
    name = "google"
    
    def __init__(self, api_key: Optional[str] = None, cx: Optional[str] = None):
        self.api_key = api_key
        self.cx = cx
    
    async def search(
        self,
        query: str,
        count: int = 10,
        **kwargs
    ) -> List[SearchResult]:
        """Search using Google Custom Search API."""
        if not self.api_key or not self.cx:
            return []
        
        try:
            import aiohttp
            
            results = []
            start = 1
            
            async with aiohttp.ClientSession() as session:
                while len(results) < count and start <= 100:
                    url = "https://www.googleapis.com/customsearch/v1"
                    params = {
                        "key": self.api_key,
                        "cx": self.cx,
                        "q": query,
                        "start": start,
                        "num": min(10, count - len(results)),
                    }
                    
                    async with session.get(url, params=params, timeout=30) as response:
                        if response.status != 200:
                            break
                        
                        data = await response.json()
                        
                        for item in data.get("items", []):
                            results.append(SearchResult(
                                title=item.get("title", ""),
                                url=item.get("link", ""),
                                snippet=item.get("snippet", ""),
                                source="google",
                            ))
                        
                        if "nextPage" not in data.get("queries", {}):
                            break
                        
                        start += 10
            
            return results[:count]
            
        except Exception as e:
            return []


# Default search engine instance
_default_search_engine: Optional[WebSearchEngine] = None


def get_search_engine() -> WebSearchEngine:
    """Get the default search engine."""
    global _default_search_engine
    if _default_search_engine is None:
        _default_search_engine = DuckDuckGoSearch()
    return _default_search_engine


def set_search_engine(engine: WebSearchEngine) -> None:
    """Set the default search engine."""
    global _default_search_engine
    _default_search_engine = engine


@tool(category="web")
class WebSearch(Tool):
    """Search the web for information."""
    
    name = "web_search"
    description = "Search the web for information. Returns titles, URLs, and snippets."
    
    async def validate_args(
        self,
        query: str,
        count: int = 10,
        **kwargs
    ) -> Optional[str]:
        """Validate search parameters."""
        if not query or not query.strip():
            return "Query cannot be empty"
        
        if count < 1:
            return "Count must be at least 1"
        
        if count > MAX_SEARCH_RESULTS:
            return f"Count cannot exceed {MAX_SEARCH_RESULTS}"
        
        return None
    
    async def execute(
        self,
        query: str,
        count: int = 10,
        **kwargs
    ) -> ToolResult:
        """
        Search the web.
        
        Args:
            query: The search query
            count: Number of results to return (1-10)
            
        Returns:
            ToolResult with search results
        """
        try:
            engine = get_search_engine()
            results = await engine.search(query, count=count)
            
            return ToolResult.ok({
                "query": query,
                "count": len(results),
                "results": [r.to_dict() for r in results],
            })
            
        except Exception as e:
            return ToolResult.error(f"Search failed: {str(e)}")


@tool(category="web")
class WebFetch(Tool):
    """Fetch and extract content from a URL."""
    
    name = "web_fetch"
    description = "Fetch a URL and extract readable content (HTML to markdown/text)."
    
    async def validate_args(
        self,
        url: str,
        **kwargs
    ) -> Optional[str]:
        """Validate URL before fetching."""
        if not url or not url.strip():
            return "URL cannot be empty"
        
        # Basic URL validation
        if not url.startswith(('http://', 'https://')):
            return "URL must start with http:// or https://"
        
        # Check for localhost/private IPs
        parsed = urllib.parse.urlparse(url)
        hostname = parsed.hostname
        
        if hostname:
            # Block localhost and private IPs
            if hostname in ('localhost', '127.0.0.1', '::1'):
                return "Access to localhost is not allowed"
            
            # Check for private IP ranges
            if re.match(r'^10\.', hostname) or \
               re.match(r'^172\.(1[6-9]|2[0-9]|3[01])\.', hostname) or \
               re.match(r'^192\.168\.', hostname):
                return "Access to private IP ranges is not allowed"
        
        return None
    
    async def execute(
        self,
        url: str,
        extract_mode: str = "markdown",
        max_chars: int = 10000,
        **kwargs
    ) -> ToolResult:
        """
        Fetch and extract content from a URL.
        
        Args:
            url: The URL to fetch
            extract_mode: Extraction mode - "markdown" or "text" (default: markdown)
            max_chars: Maximum characters to extract (default: 10000)
            
        Returns:
            ToolResult with extracted content
        """
        try:
            import aiohttp
            from urllib.parse import urljoin, urlparse
            
            headers = {
                'User-Agent': USER_AGENT,
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.5',
                'Accept-Encoding': 'gzip, deflate',
                'Connection': 'keep-alive',
            }
            
            async with aiohttp.ClientSession(headers=headers) as session:
                async with session.get(url, timeout=DEFAULT_TIMEOUT) as response:
                    if response.status >= 400:
                        return ToolResult.error(
                            f"HTTP error {response.status}: {response.reason}"
                        )
                    
                    content_type = response.headers.get('Content-Type', '')
                    
                    # Handle binary content
                    if 'image' in content_type or 'video' in content_type or 'audio' in content_type:
                        return ToolResult.ok({
                            "url": str(response.url),
                            "content_type": content_type,
                            "content": f"<Binary content: {content_type}>",
                            "size": int(response.headers.get('Content-Length', 0)),
                        })
                    
                    # Read text content
                    html_content = await response.text()
                    
                    # Extract based on mode
                    if extract_mode == "text":
                        extracted = extract_text(html_content, max_chars)
                    else:  # markdown
                        extracted = extract_markdown(html_content, url, max_chars)
                    
                    return ToolResult.ok({
                        "url": str(response.url),
                        "title": extracted.get("title", ""),
                        "content": extracted.get("content", ""),
                        "content_type": content_type,
                        "extracted_links": extracted.get("links", [])[:20],  # Limit links
                        "size": len(html_content),
                    })
                    
        except asyncio.TimeoutError:
            return ToolResult.error(f"Request timed out after {DEFAULT_TIMEOUT} seconds")
        except Exception as e:
            return ToolResult.error(f"Failed to fetch URL: {str(e)}")


def extract_text(html: str, max_chars: int) -> Dict[str, Any]:
    """Extract plain text from HTML."""
    import re
    
    # Remove script and style elements
    text = re.sub(r'<script[^>]*>.*?</script>', '', html, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL | re.IGNORECASE)
    
    # Remove HTML tags
    text = re.sub(r'<[^>]+>', ' ', text)
    
    # Normalize whitespace
    text = re.sub(r'\s+', ' ', text).strip()
    
    # Truncate
    if len(text) > max_chars:
        text = text[:max_chars] + "\n... (content truncated)"
    
    return {
        "title": "",
        "content": text,
        "links": [],
    }


def extract_markdown(html: str, base_url: str, max_chars: int) -> Dict[str, Any]:
    """Extract markdown-formatted content from HTML."""
    import re
    from urllib.parse import urljoin, urlparse
    
    links = []
    
    # Extract title
    title_match = re.search(r'<title[^>]*>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
    title = title_match.group(1).strip() if title_match else ""
    
    # Remove script and style
    content = re.sub(r'<script[^>]*>.*?</script>', '', html, flags=re.DOTALL | re.IGNORECASE)
    content = re.sub(r'<style[^>]*>.*?</style>', '', content, flags=re.DOTALL | re.IGNORECASE)
    
    # Extract links before removing tags
    link_pattern = r'<a[^>]+href=[\'"]([^\'"]+)[\'"][^>]*>(.*?)</a>'
    for match in re.finditer(link_pattern, content, re.IGNORECASE | re.DOTALL):
        href = match.group(1)
        link_text = re.sub(r'<[^>]+>', '', match.group(2)).strip()
        
        # Resolve relative URLs
        if href.startswith(('http://', 'https://')):
            full_url = href
        elif href.startswith('/'):
            parsed = urlparse(base_url)
            full_url = f"{parsed.scheme}://{parsed.netloc}{href}"
        else:
            full_url = urljoin(base_url, href)
        
        links.append({
            "text": link_text,
            "url": full_url,
        })
    
    # Convert common HTML to markdown
    # Headers
    content = re.sub(r'<h1[^>]*>(.*?)</h1>', r'# \1\n\n', content, flags=re.DOTALL | re.IGNORECASE)
    content = re.sub(r'<h2[^>]*>(.*?)</h2>', r'## \1\n\n', content, flags=re.DOTALL | re.IGNORECASE)
    content = re.sub(r'<h3[^>]*>(.*?)</h3>', r'### \1\n\n', content, flags=re.DOTALL | re.IGNORECASE)
    content = re.sub(r'<h4[^>]*>(.*?)</h4>', r'#### \1\n\n', content, flags=re.DOTALL | re.IGNORECASE)
    
    # Bold and italic
    content = re.sub(r'<strong[^>]*>(.*?)</strong>', r'**\1**', content, flags=re.DOTALL | re.IGNORECASE)
    content = re.sub(r'<b[^>]*>(.*?)</b>', r'**\1**', content, flags=re.DOTALL | re.IGNORECASE)
    content = re.sub(r'<em[^>]*>(.*?)</em>', r'*\1*', content, flags=re.DOTALL | re.IGNORECASE)
    content = re.sub(r'<i[^>]*>(.*?)</i>', r'*\1*', content, flags=re.DOTALL | re.IGNORECASE)
    
    # Code
    content = re.sub(r'<code[^>]*>(.*?)</code>', r'`\1`', content, flags=re.DOTALL | re.IGNORECASE)
    content = re.sub(r'<pre[^>]*>(.*?)</pre>', r'```\n\1\n```', content, flags=re.DOTALL | re.IGNORECASE)
    
    # Paragraphs and breaks
    content = re.sub(r'<p[^>]*>(.*?)</p>', r'\1\n\n', content, flags=re.DOTALL | re.IGNORECASE)
    content = re.sub(r'<br\s*/?>', '\n', content, flags=re.IGNORECASE)
    
    # Lists
    content = re.sub(r'<li[^>]*>(.*?)</li>', r'- \1\n', content, flags=re.DOTALL | re.IGNORECASE)
    content = re.sub(r'<ul[^>]*>.*?</ul>', lambda m: m.group(0).replace('<ul>', '').replace('</ul>', ''), 
                     content, flags=re.DOTALL | re.IGNORECASE)
    content = re.sub(r'<ol[^>]*>.*?</ol>', lambda m: m.group(0).replace('<ol>', '').replace('</ol>', ''), 
                     content, flags=re.DOTALL | re.IGNORECASE)
    
    # Remove remaining HTML tags
    content = re.sub(r'<[^>]+>', ' ', content)
    
    # Normalize whitespace
    content = re.sub(r'\n{3,}', '\n\n', content)
    content = re.sub(r'[ \t]+', ' ', content)
    
    # Truncate
    if len(content) > max_chars:
        content = content[:max_chars] + "\n\n... (content truncated)"
    
    return {
        "title": title,
        "content": content.strip(),
        "links": links,
    }
