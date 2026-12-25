"""A small Azure DevOps server: cards with revisions, WIQL by tag, states by category, pull requests."""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

PROCESSES = {
    "Basic": ("Issue", [("To Do", "Proposed"), ("Doing", "InProgress"), ("Done", "Completed")]),
    "Agile": ("User Story", [("New", "Proposed"), ("Active", "InProgress"), ("Resolved", "Resolved"),
                             ("Closed", "Completed"), ("Removed", "Removed")]),
    "Scrum": ("Product Backlog Item", [("New", "Proposed"), ("Approved", "Proposed"), ("Committed", "InProgress"),
                                       ("Done", "Completed"), ("Removed", "Removed")]),
}


class FakeAdo:
    def __init__(self, process="Agile"):
        self.type, self.states = PROCESSES[process]
        self.cards, self.prs, self.writes, self.auth = {}, {}, [], set()
        self.lock, self.redirect, self.after_read = threading.Lock(), False, None
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def handle_any(self):
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size)) if size else None
                fake.auth.add(self.headers.get("Authorization"))
                if fake.redirect:
                    self.send_response(302)
                    self.send_header("Location", "/elsewhere")
                    self.end_headers()
                    return
                with fake.lock:
                    status, answer = fake.answer(self.command, unquote(urlsplit(self.path).path), body,
                                                 parse_qs(urlsplit(self.path).query))
                if self.command == "GET" and "/workitems/" in self.path and fake.after_read:
                    fake.after_read()
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PATCH = handle_any

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def add(self, title="Add a thing", tags="ready", state=None, project="My Project", **fields):
        number = len(self.cards) + 1
        self.cards[number] = {"id": number, "rev": 1, "comments": [], "fields": {
            "System.TeamProject": project, "System.WorkItemType": self.type, "System.Title": title,
            "System.State": state or self.states[0][0], "System.Tags": tags, **fields}}
        return number

    def answer(self, method, path, body, query):
        if method != "GET" and not path.endswith("/wiql"):
            self.writes.append((method, path, body))
        found = re.fullmatch(r"/_apis/wit/workitems/(\d+)", path)
        if found:
            card = self.cards.get(int(found[1]))
            if not card:
                return 404, {"message": "TF401232: work item does not exist"}
            if method == "PATCH":
                for op in body:
                    if op["op"] == "test" and op["value"] != card["rev"]:
                        return 409, {"message": "TF26071: changed by someone else"}
                for op in body:
                    if op["path"] == "/fields/System.History":
                        card["comments"].append(op["value"])
                    elif op["path"] == "/fields/System.Tags" and op["op"] == "add":  # adds to the tags, as the service does
                        old = [t.strip() for t in (card["fields"].get("System.Tags") or "").split(";") if t.strip()]
                        new = [t.strip() for t in op["value"].split(";") if t.strip()]
                        card["fields"]["System.Tags"] = "; ".join(dict.fromkeys(old + new))
                    elif op["path"].startswith("/fields/"):
                        card["fields"][op["path"][8:]] = op["value"]
                card["rev"] += 1
            return 200, {k: card[k] for k in ("id", "rev", "fields", "multilineFieldsFormat") if k in card}
        if path == "/My Project/_apis/wit/wiql":
            tag = re.search(r"CONTAINS '(.*)'", body["query"])[1].replace("''", "'")
            return 200, {"workItems": [{"id": n} for n, c in self.cards.items()
                                       if tag.lower() in (c["fields"].get("System.Tags") or "").lower()]}
        if path == f"/My Project/_apis/wit/workitemtypes/{self.type}/states":
            return 200, {"value": [{"name": n, "category": c} for n, c in self.states]}
        if path.endswith("/pullrequests"):
            if method == "GET":
                wanted = tuple(query.get(f"searchCriteria.{k}", [""])[0] for k in ("sourceRefName", "status"))
                return 200, {"value": [p for p in self.prs.values() if (p["sourceRefName"], p["status"]) == wanted]}
            number = len(self.prs) + 1
            self.prs[number] = {"pullRequestId": number, "status": "active", **body}
            return 201, self.prs[number]
        found = re.search(r"/pullrequests/(\d+)$", path)
        if found:
            return 200, self.prs[int(found[1])]
        return 404, {"message": f"no {method} {path}"}
