"""Auth, repository and persistence against the in-memory Supabase stand-in (RLS-like scoping)."""

import pandas as pd
import pytest

from insightflow import workspace
from insightflow.models import CleaningStep
from insightflow.services import auth, persistence, repository, storage
from tests.fake_supabase import FakeSupabase


@pytest.fixture
def client():
    return FakeSupabase()


def signed_in(client, email="a@example.com", password="password123"):
    user, has_session = auth.sign_up(client, email, password)
    assert has_session
    return user, repository.get_workspace(client)


# --- auth -----------------------------------------------------------------------------------

@pytest.mark.parametrize("email, password, message", [
    ("not-an-email", "password123", "valid email"),
    ("a@example.com", "short", "at least 8"),
])
def test_sign_up_validates_input(client, email, password, message):
    with pytest.raises(auth.AuthError, match=message):
        auth.sign_up(client, email, password)


def test_sign_up_sign_out_sign_in(client):
    user, ws = signed_in(client, "Person@Example.com")
    assert user.email == "person@example.com" and ws["owner_id"] == user.id
    auth.sign_out(client)
    assert client.current_user is None
    again = auth.sign_in(client, "person@example.com", "password123")
    assert again.id == user.id


def test_wrong_password_and_duplicate_account_messages(client):
    signed_in(client)
    auth.sign_out(client)
    with pytest.raises(auth.AuthError, match="email or password is not correct"):
        auth.sign_in(client, "a@example.com", "wrong-password")
    with pytest.raises(auth.AuthError, match="already exists"):
        auth.sign_up(client, "a@example.com", "password123")


def test_email_confirmation_mode_returns_no_session():
    client = FakeSupabase(confirm_email=True)
    user, has_session = auth.sign_up(client, "b@example.com", "password123")
    assert user is not None and has_session is False


def test_reset_and_change_password(client):
    signed_in(client)
    auth.send_password_reset(client, "a@example.com")
    assert client.reset_requests == ["a@example.com"]
    with pytest.raises(auth.AuthError):
        auth.change_password(client, "short")
    auth.change_password(client, "newpassword1")
    auth.sign_out(client)
    assert auth.sign_in(client, "a@example.com", "newpassword1")


def test_service_failures_become_friendly_messages(client):
    client.fail_on.add("sign_in")
    with pytest.raises(auth.AuthError, match="Could not sign in"):
        auth.sign_in(client, "a@example.com", "password123")


# --- workspace settings -------------------------------------------------------------------

def test_update_workspace_settings(client):
    _, ws = signed_in(client)
    repository.update_workspace(client, ws["id"], name="Sales team", settings={"currency": "USD"})
    fresh = repository.get_workspace(client)
    assert fresh["name"] == "Sales team" and fresh["settings"] == {"currency": "USD"}
    with pytest.raises(repository.RepositoryError):
        repository.update_workspace(client, ws["id"], name="")


# --- persistence ----------------------------------------------------------------------------

def demo_with_settings():
    ds = workspace.load_demo("retail")
    ds.source = "upload"
    workspace.set_role(ds, "order_amount", "monetary_amount", confirmed=True)
    workspace.set_column_type(ds, "unit_price", "currency")
    workspace.add_step(ds, CleaningStep("drop_duplicates"))
    workspace.add_step(ds, CleaningStep("normalize_case", {"columns": ["category"]}))
    return ds


def test_save_and_reopen_restores_everything(client):
    _, ws = signed_in(client)
    ds = demo_with_settings()
    persistence.save_dataset(client, ws["id"], ds)
    assert ds.saved
    path = f"{ws['id']}/{ds.id}/original.csv"
    assert client.files[path] == ds.content
    record = repository.list_datasets(client, ws["id"])[0]
    assert (record["row_count"], record["column_count"], record["storage_path"]) == (4848, 13, path)

    reopened = persistence.open_dataset(client, record)
    assert reopened.id == ds.id and reopened.saved
    meta = {m.name: m for m in reopened.columns}
    assert meta["order_amount"].role_confirmed and meta["unit_price"].detected_type == "currency"
    assert [s.operation for s in reopened.steps] == ["drop_duplicates", "normalize_case"]
    pd.testing.assert_frame_equal(workspace.working(reopened)[0], workspace.working(ds)[0])


def test_sync_columns_and_steps(client):
    _, ws = signed_in(client)
    ds = workspace.load_demo("survey")
    persistence.save_dataset(client, ws["id"], ds)
    workspace.set_role(ds, "region", "location", confirmed=True)
    persistence.sync_columns(client, ws["id"], ds)
    workspace.add_step(ds, CleaningStep("drop_missing", {"columns": ["age_band"]}))
    persistence.sync_steps(client, ws["id"], ds)
    assert any(m.role == "location" and m.role_confirmed for m in repository.get_columns(client, ds.id))
    assert [s.operation for s in repository.get_steps(client, ds.id)] == ["drop_missing"]


def test_secure_delete_removes_file_rows_and_children(client):
    _, ws = signed_in(client)
    ds = demo_with_settings()
    persistence.save_dataset(client, ws["id"], ds)
    repository.save_analysis(client, dataset_id=ds.id, workspace_id=ws["id"], name="Top", source="builder",
                             query_spec={"metrics": [{"agg": "count"}]})
    record = repository.list_datasets(client, ws["id"])[0]
    persistence.delete_dataset(client, record)
    assert client.files == {}
    assert all(client.rows[t] == [] for t in ("datasets", "dataset_columns", "cleaning_steps", "saved_analyses"))


def test_delete_keeps_everything_when_the_file_cannot_be_removed(client):
    _, ws = signed_in(client)
    ds = workspace.load_demo("survey")
    persistence.save_dataset(client, ws["id"], ds)
    record = repository.list_datasets(client, ws["id"])[0]
    client.fail_on.add("remove")
    with pytest.raises(persistence.PersistenceError, match="Nothing was deleted"):
        persistence.delete_dataset(client, record)
    assert len(client.rows["datasets"]) == 1 and len(client.files) == 1


@pytest.mark.parametrize("failure, files_left, rows_left", [
    ("upload", 0, 0),                    # nothing stored
    ("insert:datasets", 0, 0),           # uploaded file removed again
    ("insert:dataset_columns", 0, 0),    # row and file removed again
])
def test_failed_save_leaves_nothing_behind(client, failure, files_left, rows_left):
    _, ws = signed_in(client)
    ds = workspace.load_demo("survey")
    client.fail_on.add(failure)
    with pytest.raises(persistence.PersistenceError):
        persistence.save_dataset(client, ws["id"], ds)
    assert not ds.saved
    assert len(client.files) == files_left and len(client.rows["datasets"]) == rows_left


def test_users_cannot_see_or_touch_each_others_data(client):
    _, ws_a = signed_in(client, "a@example.com")
    ds = workspace.load_demo("survey")
    persistence.save_dataset(client, ws_a["id"], ds)
    record_a = repository.list_datasets(client, ws_a["id"])[0]
    auth.sign_out(client)
    _, ws_b = signed_in(client, "b@example.com")
    assert repository.list_datasets(client, ws_a["id"]) == []      # RLS hides A's rows
    with pytest.raises(persistence.PersistenceError):
        persistence.open_dataset(client, record_a)                  # cannot download A's file
    with pytest.raises(persistence.PersistenceError):
        persistence.delete_dataset(client, record_a)                # cannot delete A's file
    assert len(client.files) == 1


def test_saved_analyses_round_trip(client):
    _, ws = signed_in(client)
    ds = workspace.load_demo("survey")
    persistence.save_dataset(client, ws["id"], ds)
    saved = repository.save_analysis(client, dataset_id=ds.id, workspace_id=ws["id"], name=" Regions ",
                                     source="builder", query_spec={"metrics": [{"agg": "count"}]})
    assert saved["name"] == "Regions"
    assert [a["name"] for a in repository.list_analyses(client, ds.id)] == ["Regions"]
    repository.delete_analysis(client, saved["id"])
    assert repository.list_analyses(client, ds.id) == []
    with pytest.raises(repository.RepositoryError):
        repository.save_analysis(client, dataset_id=ds.id, workspace_id=ws["id"], name="  ", source="builder",
                                 query_spec={})


def test_storage_paths_are_validated():
    assert storage.dataset_path("w", "d", "csv") == "w/d/original.csv"
    with pytest.raises(storage.StorageError):
        storage.dataset_path("w", "d", "exe")
