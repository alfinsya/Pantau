"""TEST_ONLY M02 contracts, Unicode matching, version history and PostgreSQL isolation."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from pantau.database import set_context
from pantau.matching import canonical_term, matches, tokens


def project(client, workspace_id, **changes):
    response = client.post(
        "/v1/projects", json={"workspace_id": workspace_id, "name": "TEST_ONLY Proyek", **changes}
    )
    assert response.status_code == 201, response.text
    return response.json()


def brand(client, project_id, **changes):
    response = client.post(f"/v1/projects/{project_id}/brands", json={"name": "TEST_ONLY Brand", **changes})
    assert response.status_code == 201, response.text
    return response.json()


def test_unicode_literal_and_confirmation_semantics():
    assert canonical_term("  Ｓｔｒａße  ") == "strasse"
    assert canonical_term("Cafe\u0301") == canonical_term("CAFÉ")
    assert tokens("Kopi—Baru") == ["kopi", "baru"]
    assert matches("TEST_ONLY: kopi-baru!", [["kopi", "baru"]], "literal_tokens")
    assert not matches("TEST_ONLY: kopibaru", [["kopi", "baru"]], "literal_tokens")
    assert not matches("TEST_ONLY kopian", [["kopi"]], "literal_tokens")
    assert not matches("TEST_ONLY kopi", [["kopi"]], "confirmed_assignment")
    assert matches("TEST_ONLY tidak cocok", [["kopi"]], "confirmed_assignment", confirmed=True)
    with pytest.raises(ValueError):
        matches("TEST_ONLY", [], "semantic")


@pytest.mark.integration
def test_project_create_list_detail_update_and_persistence(context, workspace):
    _, clients, _, admin, _ = context
    owner, analyst, viewer = (clients[k] for k in ["owner", "analyst", "viewer"])
    first = project(owner, workspace)
    assert first["timezone"] == "Asia/Jakarta" and first["version"] == 1
    assert viewer.get(f"/v1/projects?workspace_id={workspace}").json() == [first]
    assert viewer.get(f"/v1/projects/{first['id']}").json() == first
    body = {"name": "TEST_ONLY Diubah", "timezone": "Europe/Warsaw", "expected_version": 1}
    saved = analyst.put(f"/v1/projects/{first['id']}", json=body)
    assert saved.status_code == 200 and saved.json()["version"] == 2
    assert owner.put(f"/v1/projects/{first['id']}", json=body).status_code == 409
    with admin.connect() as conn:
        stored = conn.execute(
            text("SELECT name,timezone FROM projects WHERE id=:id"), {"id": first["id"]}
        ).one()
        assert tuple(stored) == ("TEST_ONLY Diubah", "Europe/Warsaw")
    omitted = analyst.put(f"/v1/projects/{first['id']}", json={"name": "TEST_ONLY", "expected_version": 2})
    assert omitted.status_code == 422
    assert viewer.get(f"/v1/projects/{first['id']}").json()["timezone"] == "Europe/Warsaw"


@pytest.mark.integration
@pytest.mark.parametrize("name", ["", "   ", "\x00", "x" * 101, "!!!", "___", "\u0301"])
def test_invalid_project_names(context, workspace, name):
    _, clients, _, _, _ = context
    response = clients["owner"].post("/v1/projects", json={"workspace_id": workspace, "name": name})
    assert response.status_code == 422


@pytest.mark.integration
@pytest.mark.parametrize("zone", ["Invalid/Nowhere", "+07:00", "../Asia/Jakarta", "", "PST"])
def test_invalid_timezone(context, workspace, zone):
    _, clients, _, _, _ = context
    response = clients["owner"].post(
        "/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY", "timezone": zone}
    )
    assert response.status_code == 422
    assert "timezone" in response.json()["field_errors"][0]["message"].lower()
    zones = clients["viewer"].get("/v1/timezones").json()
    assert "Asia/Jakarta" in zones and "UTC" in zones


@pytest.mark.integration
def test_brand_update_preserves_history_and_noop(context, workspace):
    _, clients, _, admin, _ = context
    owner, analyst, viewer = (clients[k] for k in ["owner", "analyst", "viewer"])
    p = project(owner, workspace)
    b = brand(analyst, p["id"], aliases=["TEST_ONLY Alias"])
    url = f"/v1/projects/{p['id']}/brands/{b['id']}"
    assert viewer.get(url).json() == b
    assert viewer.get(f"/v1/projects/{p['id']}/brands").json() == [b]
    definition = {
        "name": "TEST_ONLY Nama baru",
        "aliases": ["TEST_ONLY Café"],
        "match_mode": "confirmed_assignment",
        "expected_version": 1,
    }
    saved = owner.put(url, json=definition)
    assert saved.status_code == 200 and saved.json()["current_rule_version"] == 2
    history = viewer.get(url + "/rule-versions").json()
    assert [x["version"] for x in history] == [2, 1]
    assert history[1] == b["current_rule"]
    assert history[0]["created_by"] == saved.json()["current_rule"]["created_by"]
    assert history[0]["normalizer_version"] == "unicode_nfkc_casefold_v1"
    assert owner.put(url, json=definition).status_code == 409
    definition["expected_version"] = 2
    assert owner.put(url, json=definition).json()["current_rule_version"] == 2
    assert len(viewer.get(url + "/rule-versions").json()) == 2
    # Even an administrative connection cannot rewrite stored rule history via UPDATE/DELETE.
    for operation in [
        "UPDATE brand_rule_versions SET brand_name=brand_name",
        "DELETE FROM brand_rule_versions",
    ]:
        with pytest.raises(DBAPIError), admin.begin() as conn:
            conn.execute(text(operation))


@pytest.mark.integration
@pytest.mark.parametrize(
    "aliases",
    [
        ["TEST_ONLY Straße", "TEST_ONLY STRASSE"],
        ["TEST_ONLY ＡＣＭＥ", "TEST_ONLY acme"],
        ["TEST_ONLY Café", "TEST_ONLY Cafe\u0301"],
        ["TEST_ONLY Brand"],
        [" "],
        ["TEST_ONLY A"] * 51,
        ["TEST_ONLY Kopi-Baru", "TEST_ONLY Kopi Baru"],
    ],
)
def test_invalid_or_duplicate_aliases(context, workspace, aliases):
    _, clients, _, _, _ = context
    p = project(clients["owner"], workspace)
    response = clients["owner"].post(
        f"/v1/projects/{p['id']}/brands", json={"name": "TEST_ONLY Brand", "aliases": aliases}
    )
    assert response.status_code == 422
    assert clients["owner"].get(f"/v1/projects/{p['id']}/brands").json() == []


@pytest.mark.integration
def test_brand_name_normalization_conflict_rolls_back(context, workspace):
    _, clients, _, _, _ = context
    owner = clients["owner"]
    p = project(owner, workspace)
    b = brand(owner, p["id"], name="TEST_ONLY Straße")
    second = brand(owner, p["id"], name="TEST_ONLY Dua")
    response = owner.post(f"/v1/projects/{p['id']}/brands", json={"name": "TEST_ONLY STRASSE"})
    assert response.status_code == 409
    url = f"/v1/projects/{p['id']}/brands/{second['id']}"
    response = owner.put(
        url, json={"name": b["name"], "aliases": [], "match_mode": "literal_tokens", "expected_version": 1}
    )
    assert response.status_code == 409
    assert len(owner.get(url + "/rule-versions").json()) == 1


@pytest.mark.integration
def test_permissions_and_cross_workspace_resources(context, workspace):
    app, clients, identities, _, _ = context
    p = project(clients["owner"], workspace)
    b = brand(clients["owner"], p["id"])
    purl = f"/v1/projects/{p['id']}"
    burl = purl + f"/brands/{b['id']}"
    outsider_workspace = clients["outsider"].post("/v1/workspaces", json={"name": "TEST_ONLY B"}).json()["id"]
    for url in [
        f"/v1/projects?workspace_id={workspace}",
        purl,
        purl + "/brands",
        burl,
        burl + "/rule-versions",
    ]:
        assert clients["outsider"].get(url).status_code == 404
    assert clients["owner"].get(f"/v1/projects?workspace_id={outsider_workspace}").status_code == 404
    for label in ["viewer", "outsider"]:
        expected = 403 if label == "viewer" else 404
        client = clients[label]
        assert (
            client.post("/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY"}).status_code
            == expected
        )
        assert (
            client.put(purl, json={"name": "TEST_ONLY", "timezone": "UTC", "expected_version": 1}).status_code
            == expected
        )
        assert client.post(purl + "/brands", json={"name": "TEST_ONLY"}).status_code == expected
        assert (
            client.put(
                burl,
                json={
                    "name": "TEST_ONLY",
                    "aliases": [],
                    "match_mode": "literal_tokens",
                    "expected_version": 1,
                },
            ).status_code
            == expected
        )
    # A valid brand ID under the wrong project is also hidden, even inside the same workspace.
    p2 = project(clients["owner"], workspace, name="TEST_ONLY Kedua")
    assert clients["owner"].get(f"/v1/projects/{p2['id']}/brands/{b['id']}").status_code == 404
    with TestClient(app) as anonymous:
        assert anonymous.get(purl).status_code == 401
    assert clients["owner"].get(f"/v1/projects/{uuid4()}").status_code == 404


@pytest.mark.integration
def test_rls_and_composite_tenant_foreign_keys(context, workspace):
    _, clients, identities, _, runtime = context
    p = project(clients["owner"], workspace)
    brand(clients["owner"], p["id"])
    for subject in [None, UUID(identities["outsider"]["subject"])]:
        with runtime.begin() as conn:
            if subject:
                set_context(conn, subject)
            for table in ["projects", "brands", "brand_rule_versions"]:
                assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
    with runtime.begin() as conn:
        set_context(conn, UUID(identities["viewer"]["subject"]), UUID(workspace), "viewer")
        assert conn.execute(text("UPDATE projects SET name=name")).rowcount == 0
    other = clients["outsider"].post("/v1/workspaces", json={"name": "TEST_ONLY B"}).json()["id"]
    with pytest.raises(DBAPIError), runtime.begin() as conn:
        set_context(conn, UUID(identities["outsider"]["subject"]), UUID(other), "owner")
        conn.execute(
            text(
                "INSERT INTO brands(id,workspace_id,project_id,name,name_key) "
                "VALUES(:id,:w,:p,'TEST_ONLY','test_only')"
            ),
            {"id": uuid4(), "w": other, "p": p["id"]},
        )


@pytest.mark.integration
def test_concurrent_rule_edits_have_one_new_head(context, workspace):
    _, clients, _, _, _ = context
    p = project(clients["owner"], workspace)
    b = brand(clients["owner"], p["id"])
    url = f"/v1/projects/{p['id']}/brands/{b['id']}"

    def save(label):
        return (
            clients[label]
            .put(
                url,
                json={
                    "name": "TEST_ONLY " + label,
                    "aliases": [],
                    "match_mode": "literal_tokens",
                    "expected_version": 1,
                },
            )
            .status_code
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, ["owner", "analyst"])) == [200, 409]
    assert len(clients["owner"].get(url + "/rule-versions").json()) == 2
