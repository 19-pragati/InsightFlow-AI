from insightflow.ui import state


def test_init_state_gives_each_session_fresh_containers():
    a, b = {}, {}
    state.init_state(a)
    state.init_state(b)
    a[state.FRAMES]["x"] = 1
    a[state.QA_HISTORY].append("q")
    assert b[state.FRAMES] == {} and b[state.QA_HISTORY] == []


def test_init_state_keeps_existing_values():
    s = {state.ACTIVE_DATASET: "abc"}
    state.init_state(s)
    assert s[state.ACTIVE_DATASET] == "abc"


def test_clear_user_data_removes_client_and_user():
    s = {}
    state.init_state(s)
    s[state.SB_CLIENT] = object()
    s[state.USER] = {"id": "u1"}
    s[state.FRAMES]["d1"] = "frame"
    state.clear_user_data(s)
    assert state.SB_CLIENT not in s
    assert s[state.USER] is None and s[state.FRAMES] == {}


def test_question_history_is_capped():
    s = {}
    state.init_state(s)
    for i in range(25):
        state.push_question(s, i)
    assert s[state.QA_HISTORY] == list(range(15, 25))
