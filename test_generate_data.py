import pandas as pd

from generate_data import N_ERRORS, generate


def test_same_data_every_run():
    a, b = generate(), generate()
    for name in a:
        pd.testing.assert_frame_equal(a[name], b[name])


def test_provision_never_negative():
    mov = generate()["provision_movements"].sort_values(["installation_id", "month", "movement_id"])
    running = mov.groupby("installation_id").amount_eur.cumsum()
    assert running.min() >= -0.005


def test_all_error_types_present():
    counts = generate()["warranty_costs"].error.value_counts()
    for kind in ["missing_installation", "wrong_wbs", "duplicate"]:
        assert counts[kind] == N_ERRORS


def test_check_figures_match_readme():
    # the README and the report are checked against these numbers
    t = generate()
    assert round(t["warranty_costs"].cost_eur.sum(), 2) == 3600969.35
    assert round(t["provision_movements"].amount_eur.sum(), 2) == 1502464.38


def test_errors_are_detectable_from_data():
    t = generate()
    costs, inst = t["warranty_costs"], t["installations"]
    wbs = costs.installation_id.map(inst.set_index("installation_id").wbs_element)
    missing = costs.installation_id == ""
    wrong = ~missing & (costs.wbs_element != wbs)
    dup = costs.duplicated(["installation_id", "posting_date", "cost_type", "cost_eur"])
    assert (missing == (costs.error == "missing_installation")).all()
    assert (wrong == (costs.error == "wrong_wbs")).all()
    assert (dup == (costs.error == "duplicate")).all()
