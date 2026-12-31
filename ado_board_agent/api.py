"""Azure DevOps REST 7.1: the few calls this tool needs."""
import base64
import html
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

V = "api-version=7.1"
CRITERIA = "Microsoft.VSTS.Common.AcceptanceCriteria"
REPRO = "Microsoft.VSTS.TCM.ReproSteps"  # where bugs keep their text
RANKS = ("Microsoft.VSTS.Common.StackRank", "Microsoft.VSTS.Common.BacklogPriority")


class ApiError(RuntimeError):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


class Conflict(ApiError):
    """The card changed after it was read."""


def read_token():
    token = os.environ.get("ADO_TOKEN", "").strip()
    path = os.environ.get("ADO_TOKEN_FILE", "").strip()
    if not token and path:
        try:
            token = Path(path).expanduser().read_text(encoding="utf-8-sig").strip()
        except OSError as e:
            raise ApiError(f"cannot read ADO_TOKEN_FILE: {e.strerror}") from None
        except ValueError:  # such as a file that was written with > in Windows PowerShell
            raise ApiError("cannot read ADO_TOKEN_FILE: it is not saved as UTF-8 text") from None
    if not token:
        raise ApiError("no token: set ADO_TOKEN, or ADO_TOKEN_FILE to a file that holds it")
    return token


class _Text(HTMLParser):
    BLOCKS = {"p", "div", "br", "li", "ul", "ol", "tr", "table", "pre", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.pre = [], 0

    def handle_starttag(self, tag, attrs):
        self.pre += tag == "pre"
        if tag in self.BLOCKS:
            self.parts.append("\n- " if tag == "li" else "\n")

    def handle_endtag(self, tag):
        self.pre -= tag == "pre" and self.pre > 0
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        # Spaces that count, in code and as &nbsp;, are kept through the trimming in to_text.
        data = data.replace("\xa0", "\0")
        self.parts.append(data.replace("\t", "    ").replace(" ", "\0") if self.pre else data)


def to_text(body, form="html"):
    """A card field as plain text. Markdown is left as it is."""
    if (form or "").lower() == "markdown":
        return (body or "").strip("\n")
    parser = _Text()
    parser.feed(body or "")
    parser.close()
    lines = [line.strip() for line in "".join(parser.parts).splitlines()]
    lines = [line.replace("\0", " ").rstrip() for line in lines]
    return re.sub(r"^-\n", "- ", "\n".join(line for line in lines if line), flags=re.M)


def to_html(text):
    return html.escape(text).replace("\n", "<br>")


def split_tags(value):
    return [t.strip() for t in (value or "").split(";") if t.strip()]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would send the token to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


class Boards:
    def __init__(self, organization, project, token, dry_run=False, log=lambda text: None):
        url = urllib.parse.urlsplit(organization)
        if url.scheme != "https" and url.hostname not in ("127.0.0.1", "localhost"):
            raise ApiError("organization must be an https address, such as https://dev.azure.com/your-org")
        self.url, self.project, self.token = organization.rstrip("/"), project, token
        self.path = "/" + urllib.parse.quote(project, safe="")
        self.dry_run, self.log = dry_run, log
        self._open = urllib.request.build_opener(_NoRedirect).open
        self._states = {}

    def auth(self):
        return "Basic " + base64.b64encode(f":{self.token}".encode()).decode()

    def call(self, method, path, data=None, patch=False, write=True):
        if method != "GET" and write and self.dry_run:
            self.log(f"would send {method} {path.split('?')[0]} {json.dumps(data)}")
            return {}
        kind = "application/json-patch+json" if patch else "application/json"
        request = urllib.request.Request(
            self.url + path, method=method, data=None if data is None else json.dumps(data).encode(),
            headers={"Authorization": self.auth(), "Content-Type": kind, "Accept": "application/json"})
        try:
            with self._open(request, timeout=30) as response:
                body = response.read()
        except urllib.error.HTTPError as e:
            with e:
                raw = e.read().decode(errors="replace")
            if 300 <= e.code < 400:
                raise ApiError("Azure DevOps answered with a sign-in page: check the token", e.code) from None
            try:
                detail = str(json.loads(raw).get("message", ""))[:300]
            except (ValueError, AttributeError):
                detail = ""
            error = Conflict if e.code in (409, 412) else ApiError
            raise error(f"Azure DevOps refused {method} {path.split('?')[0]}: HTTP {e.code} {detail}".strip(), e.code) from None
        except OSError as e:
            raise ApiError(f"cannot reach {self.url}: {getattr(e, 'reason', None) or e}") from None
        try:
            return json.loads(body) if body.strip() else {}
        except ValueError:
            raise ApiError("Azure DevOps answered with something other than JSON: check the token") from None

    # Cards

    def card(self, number):
        raw = self.call("GET", f"/_apis/wit/workitems/{int(number)}?{V}")
        f = raw["fields"]
        if f["System.TeamProject"].lower() != self.project.lower():
            raise ApiError(f"card {number} is in another project")
        forms = raw.get("multilineFieldsFormat") or {}
        text = {name: to_text(f.get(name), forms.get(name)) for name in ("System.Description", REPRO, CRITERIA)}
        rank = next((f[r] for r in RANKS if r in f), float("inf"))
        return {"id": raw["id"], "rev": raw["rev"], "type": f["System.WorkItemType"], "title": f["System.Title"],
                "state": f["System.State"], "tags": split_tags(f.get("System.Tags")), "rank": rank,
                "description": "\n\n".join(t for t in (text["System.Description"], text[REPRO]) if t), "criteria": text[CRITERIA],
                "url": f"{self.url}{self.path}/_workitems/edit/{raw['id']}"}

    def tagged(self, tag):
        """Numbers of the project's cards that have the tag."""
        quoted = tag.replace("'", "''")
        query = ("SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = @project "
                 f"AND [System.Tags] CONTAINS '{quoted}'")
        found = self.call("POST", f"{self.path}/_apis/wit/wiql?$top=200&{V}", {"query": query}, write=False)
        return [w["id"] for w in found["workItems"]]

    def state(self, card_type, category):
        """The first state of a category (Proposed, InProgress, Completed) for a card type, read from the project."""
        if card_type not in self._states:
            kind = urllib.parse.quote(card_type, safe="")
            self._states[card_type] = self.call("GET", f"{self.path}/_apis/wit/workitemtypes/{kind}/states?{V}")["value"]
        for s in self._states[card_type]:
            if s["category"] == category:
                return s["name"]
        raise ApiError(f"card type {card_type} has no {category} state")

    def category(self, card):
        self.state(card["type"], "Proposed")
        return next((s["category"] for s in self._states[card["type"]] if s["name"] == card["state"]), "")

    def update(self, card, comment, state=None, tags=None):
        """Change a card only if nobody has changed it since it was read; otherwise raise Conflict."""
        ops = [{"op": "test", "path": "/rev", "value": card["rev"]},
               {"op": "add", "path": "/fields/System.History", "value": to_html(comment)}]
        if state and state != card["state"]:
            ops.append({"op": "add", "path": "/fields/System.State", "value": state})
        if tags is not None and tags != card["tags"]:
            # "add" would keep the old tags as well.
            ops.append({"op": "replace", "path": "/fields/System.Tags", "value": "; ".join(tags)})
        return self.call("PATCH", f"/_apis/wit/workitems/{card['id']}?{V}", ops, patch=True)

    # Azure Repos pull requests

    def _repo(self, repo):
        return f"{self.path}/_apis/git/repositories/{urllib.parse.quote(repo, safe='')}"

    def open_pr(self, repo, branch, base, title, body, card):
        search = urllib.parse.urlencode({"searchCriteria.sourceRefName": f"refs/heads/{branch}",
                                         "searchCriteria.status": "active"})
        found = self.call("GET", f"{self._repo(repo)}/pullrequests?{search}&{V}").get("value")
        pr = found[0] if found else self.call("POST", f"{self._repo(repo)}/pullrequests?{V}", {
            "sourceRefName": f"refs/heads/{branch}", "targetRefName": f"refs/heads/{base}", "title": title[:400],
            "description": body[:4000], "workItemRefs": [{"id": str(card)}]})
        number = pr.get("pullRequestId", 0)
        return {"number": number, "url": f"{self.url}{self.path}/_git/{urllib.parse.quote(repo)}/pullrequest/{number}"}

    def pr(self, repo, number):
        p = self.call("GET", f"{self._repo(repo)}/pullrequests/{int(number)}?{V}")
        return {"merged": p["status"] == "completed", "status": p["status"],
                "commit": (p.get("lastMergeSourceCommit") or {}).get("commitId", "")}
