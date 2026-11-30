"""TEST_ONLY bounded search and workspace/dataset authorization."""

import json


def test_global_name_search_is_scoped_and_excludes_archived_datasets(context, workspace):
    clients = context[1]
    owner = clients["owner"]
    project = owner.post("/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY_search"}).json()[
        "id"
    ]
    base = f"/v1/projects/{project}"
    dataset = owner.post(
        base + "/datasets/import",
        files={"file": ("TEST_ONLY_search.json", json.dumps([{"value": 1}]).encode())},
    ).json()["dataset_id"]
    forbidden = (
        clients["outsider"].post("/v1/workspaces", json={"name": "TEST_ONLY_search forbidden"}).json()["id"]
    )
    result = owner.get("/v1/search?q=TEST_ONLY_search")
    assert result.status_code == 200, result.text
    items = result.json()["items"]
    assert {project, dataset} <= {item["id"] for item in items}
    assert forbidden not in {item["id"] for item in items}
    assert dataset in {
        item["id"] for item in clients["viewer"].get("/v1/search?q=TEST_ONLY_search").json()["items"]
    }
    assert dataset not in {
        item["id"] for item in clients["outsider"].get("/v1/search?q=TEST_ONLY_search").json()["items"]
    }
    name = owner.get(base + "/datasets").json()[0]["name"]
    assert owner.delete(base + f"/datasets/{dataset}", params={"confirm_name": name}).status_code == 200
    assert dataset not in {item["id"] for item in owner.get("/v1/search?q=TEST_ONLY_search").json()["items"]}
