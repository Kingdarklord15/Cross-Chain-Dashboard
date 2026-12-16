from itertools import combinations

from hypothesis import given, settings
from hypothesis import strategies as st

from overscope import sim
from overscope.catalog import load
from overscope.solver import greedy, minimum_cover, plan

G, M = load("google"), load("microsoft")
names = st.sampled_from("abcdefg")
problems = st.tuples(
    st.lists(st.frozensets(names, min_size=1, max_size=4), min_size=1, max_size=7),
    st.fixed_dictionaries({n: st.integers(1, 30).map(float) for n in "abcdefg"}))


def brute_force(options, cost):
    return min(sum(cost[p] for p in c) for r in range(1, 8) for c in combinations("abcdefg", r)
               if all(o & set(c) for o in options))


@given(problems)
@settings(max_examples=400, deadline=None)
def test_cover_is_optimal(problem):
    options, cost = problem
    total, chosen = minimum_cover(options, cost)
    assert all(o & chosen for o in options)
    assert abs(total - sum(cost[p] for p in chosen)) < 1e-9
    assert abs(total - brute_force(options, cost)) < 1e-9
    assert total <= greedy(options, cost)[0] + 1e-9


@given(st.sets(st.sampled_from(sorted(G.permissions)), max_size=6), st.sets(st.sampled_from(sorted(G.calls)), max_size=15))
@settings(max_examples=200, deadline=None)
def test_plan_allows_every_call(held, calls):
    p = plan(G, held, calls)
    final = set(p.keep) | set(p.add)
    assert all(G.calls[c] & final for c in calls)
    assert set(p.keep) | set(p.drop) == held and not set(p.add) & held


def test_mail_sender_needs_only_send():
    p = plan(G, {"https://mail.google.com/", "drive"}, {"gmail.users.messages.send"})
    assert p.add == ("gmail.send",) and set(p.drop) == {"https://mail.google.com/", "drive"}


def test_limited_permission_is_a_hint_not_a_swap():
    p = plan(G, {"drive"}, {"drive.files.get"})
    assert p.add == ("drive.readonly",)
    assert "drive.file" in p.narrower


def test_limited_permission_is_kept_when_the_app_already_lives_on_it():
    p = plan(G, {"drive.file"}, {"drive.files.get", "drive.files.create"})
    assert p.keep == ("drive.file",) and not p.add


def test_unknown_call_blocks_the_plan():
    assert not plan(G, {"drive"}, {"drive.files.get", "drive.something.new"}).changes


def test_permissions_we_cannot_judge_are_kept():
    assert "userinfo.email" in plan(G, {"drive", "userinfo.email"}, {"drive.files.get"}).keep


def test_microsoft_mail_reader():
    assert plan(M, {"Mail.ReadWrite"}, {"GET /me/messages"}).add == ("Mail.Read",)


def test_demo_apps_use_real_calls_they_are_allowed_to_make():
    for a in sim.APPS:
        cat = load(a.vendor)
        for call in a.calls:
            assert cat.calls[call] & set(a.permissions), (a.id, call)
