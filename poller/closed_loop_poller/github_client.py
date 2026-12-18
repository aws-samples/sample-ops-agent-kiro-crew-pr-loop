"""Minimal GitHub REST client built on urllib (no third-party packages).

The token is sent only in the Authorization header. It is never part of a
URL, an exception message, or a log field.
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

_NEXT_LINK = re.compile(r'<([^>]+)>;\s*rel="next"')


class GitHubError(Exception):
    def __init__(self, status: int, method: str, path: str, message: str):
        super().__init__("GitHub API %s %s returned HTTP %d: %s" % (method, path, status, message))
        self.status = status


class GitHubClient:
    def __init__(self, repo: str, token: str, api_url: str = "https://api.github.com", timeout: int = 30):
        self.repo = repo
        self._token = token
        self.api_url = api_url.rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, url: str, body: Optional[Dict[str, Any]] = None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Accept", "application/vnd.github+json")
        request.add_header("X-GitHub-Api-Version", "2022-11-28")
        request.add_header("User-Agent", "closed-loop-poller")
        request.add_header("Authorization", "Bearer " + self._token)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        path = urllib.parse.urlsplit(url).path
        try:
            # The URL always starts with the configured https API base URL.
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # nosec B310
                payload = response.read().decode("utf-8")
                link = response.headers.get("Link", "")
        except urllib.error.HTTPError as exc:
            try:
                message = json.loads(exc.read().decode("utf-8")).get("message", "")
            except Exception:
                message = exc.reason or ""
            raise GitHubError(exc.code, method, path, str(message)) from None
        return (json.loads(payload) if payload else None), link

    def _url(self, path: str, query: Optional[Dict[str, Any]] = None) -> str:
        url = self.api_url + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        return url

    def _get_all(self, path: str, query: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        params = dict(query or {})
        params.setdefault("per_page", 100)
        url: Optional[str] = self._url(path, params)
        items: List[Dict[str, Any]] = []
        while url:
            page, link = self._request("GET", url)
            items.extend(page or [])
            match = _NEXT_LINK.search(link or "")
            url = match.group(1) if match and match.group(1).startswith(self.api_url) else None
        return items

    # Reads

    def authenticated_login(self) -> str:
        user, _ = self._request("GET", self._url("/user"))
        return user["login"]

    def list_open_pulls(self, label: str) -> List[Dict[str, Any]]:
        pulls = self._get_all("/repos/%s/pulls" % self.repo, {"state": "open"})
        return [p for p in pulls if label in {lab.get("name") for lab in p.get("labels", [])}]

    def commit_status(self, sha: str, context: str) -> Optional[str]:
        """State of one status context on a commit, or None if it is not set."""
        combined, _ = self._request("GET", self._url("/repos/%s/commits/%s/status" % (self.repo, sha), {"per_page": 100}))
        for status in (combined or {}).get("statuses", []):
            if status.get("context") == context:
                return status.get("state")
        return None

    def review_comments(self, number: int) -> List[Dict[str, Any]]:
        return self._get_all("/repos/%s/pulls/%d/comments" % (self.repo, number))

    def issue_comments(self, number: int) -> List[Dict[str, Any]]:
        return self._get_all("/repos/%s/issues/%d/comments" % (self.repo, number))

    # GitHub App (the client is built with the App JWT or the installation token as bearer)

    def get_app(self) -> Dict[str, Any]:
        app, _ = self._request("GET", self._url("/app"))
        return app

    def create_installation_token(self, installation_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        token, _ = self._request("POST", self._url("/app/installations/%s/access_tokens" % installation_id), body)
        return token

    def revoke_installation_token(self) -> None:
        self._request("DELETE", self._url("/installation/token"))

    # Writes (never called in dry-run mode)

    def add_labels(self, number: int, labels: List[str]) -> None:
        self._request("POST", self._url("/repos/%s/issues/%d/labels" % (self.repo, number)), {"labels": labels})

    def post_comment(self, number: int, body: str) -> None:
        self._request("POST", self._url("/repos/%s/issues/%d/comments" % (self.repo, number)), {"body": body})
