"""一次性操作：把线上 A/B/C/D 四题的 display_id 改为 1000-1003。"""

import json
from urllib.request import Request, urlopen


def api(
    method: str, path: str, token: str | None = None, body: dict | None = None
) -> dict:
    request = Request(
        "http://127.0.0.1:8000/api" + path,
        method=method,
        data=json.dumps(body).encode() if body else None,
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        },
    )
    return json.loads(urlopen(request).read())


token = api("POST", "/auth/login", body={"username": "admin", "password": "123456"})[
    "access_token"
]
for old, new in [("A", "1000"), ("B", "1001"), ("C", "1002"), ("D", "1003")]:
    api("PATCH", f"/problems/{old}", token=token, body={"display_id": new})
    print(f"{old} -> {new}")
page = api("GET", "/problems", token=token)
print([(item["display_id"], item["title"]) for item in page["items"]])
