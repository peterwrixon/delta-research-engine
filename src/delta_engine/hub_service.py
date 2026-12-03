"""Finite, requested one-to-one Hub appointments. All prices and transfers are integer pence."""

from collections import Counter
from datetime import date

from .hub import check_integer
from .inputs import fields, label
from .payment_schedule import require

ACTIVITIES = {"advice", "job-search", "accredited", "plan", "approved-learning", "community"}
FLEX = ACTIVITIES - {"advice", "community"}
MONEY = (
    "session_rate",
    "ap_cap",
    "monthly_flat",
    "training_stipend",
    "training_bonus",
    "onboarding",
    "flex_monthly",
    "flex_bonus",
    "setup",
    "transition",
    "staff_day",
    "estate_day",
    "common_admin",
    "current_service",
)
COUNTS = (
    "staff",
    "slots_per_staff_day",
    "accessible_slots_day",
    "slot_minutes",
    "due_days",
    "expense_lag_days",
    "session_minutes",
    "session_limit",
    "central_share_percent",
)


def settings(s):
    fields(
        s,
        (
            *MONEY,
            *COUNTS,
            "provider",
            "access",
            "mechanism",
            "legal",
            "expenses",
            "settlement_lag_days",
            "extensions",
            "extension_costs",
            "modular",
            "include_community",
        ),
        ("participant_location",),
    )
    require(
        type(s["modular"]) is bool and type(s["include_community"]) is bool,
        "expected boolean pathway switches",
    )
    require(s.get("participant_location", "spoke") in {"spoke", "home"}, "unknown participant location")
    for key in (*MONEY, *COUNTS):
        check_integer(key, s[key], int(key in ("session_minutes", "slot_minutes")))
    if s["settlement_lag_days"] is not None:
        check_integer("settlement_lag_days", s["settlement_lag_days"])
    require(s["central_share_percent"] <= 100, "central funding share exceeds 100%")
    label(s["provider"], "provider")
    for key, choices in (
        ("access", ("claimants", "universal")),
        ("expenses", ("direct", "reimburse", "self")),
        ("legal", ("preferred", "earnings", "offset", "earnings-unknown-ctr", "cap-count")),
        ("mechanism", ("C0", "C1", "C2", "C3", "C4a", "C4b", "C4c", "C4d")),
    ):
        require(s[key] in choices, f"unsupported {key}")
    fields(s["extension_costs"], ("wallet", "licence", "incubation"))
    for key, value in s["extension_costs"].items():
        check_integer(key, value)
    ext = s["extensions"]
    require(
        isinstance(ext, list) and len(ext) == len(set(ext)) and set(ext) <= s["extension_costs"].keys(),
        "invalid or duplicate extension",
    )


def service_inputs(data):
    fields(
        data,
        (
            "name",
            "nation",
            "authority",
            "start",
            "end",
            "ordinary_payment",
            "days",
            "people",
            "spells",
            "requests",
        ),
    )
    require((data["start"], data["end"]) == ("2026-10-01", "2026-10-31"), "only October 2026 AP reviewed")
    require(
        data["nation"] in ("England", "Wales", "Scotland"),
        "NI requires separate rates, institutions and costing",
    )
    label(data["authority"], "authority")
    start, end = date.fromisoformat(data["start"]), date.fromisoformat(data["end"])
    days = [date.fromisoformat(d) for d in data["days"]]
    require(days == sorted(set(days)) and all(start <= d <= end for d in days), "invalid service days")
    for name, p in data["people"].items():
        label(name, "participant")
        require(
            name not in {"DWP", "central government", "council", "travel provider"} and "/" not in name,
            "participant must have a distinct payee ID",
        )
        fields(
            p,
            ("household", "pay_eligible", "expenses_eligible", "accessible"),
            ("unresolved_interactions", "access_barrier"),
        )
        if "access_barrier" in p:
            label(p["access_barrier"], "self-reported access barrier")
        require(
            isinstance(p.get("unresolved_interactions", []), list)
            and all(isinstance(x, str) and x.strip() for x in p.get("unresolved_interactions", [])),
            "invalid unresolved interaction",
        )
        require(
            all(type(p[k]) is bool for k in ("pay_eligible", "expenses_eligible", "accessible")),
            "expected boolean",
        )
        require(
            p["household"] in (None, "C06", "P2-C07", "SYN-no-sessions", "SYN-binding-cap"),
            "unknown household",
        )
    spells = {}
    for key, (person, begins, ends) in data["spells"].items():
        first, last = date.fromisoformat(begins), date.fromisoformat(ends)
        require(person in data["people"] and start <= first <= last <= end, "invalid spell")
        require(
            all(p != person or last < a or first > b for p, a, b in spells.values()),
            "overlapping spells for person",
        )
        spells[key] = (person, first, last)
    seen, milestones, requests = set(), set(), []
    for r in data["requests"]:
        fields(
            r,
            ("id", "spell", "from", "activity", "minutes", "intent", "expense"),
            ("milestone", "expense_kind"),
        )
        require(
            r.get("expense_kind", "travel") == "travel",
            "only travel costs supported; childcare requires matched UC and service invoices",
        )
        rid = label(r["id"], "request")
        require(rid not in seen, "duplicate request")
        seen.add(rid)
        person, first, last = spells[r["spell"]]
        ready = date.fromisoformat(r["from"])
        require(first <= ready <= last, "request outside spell")
        require(
            r["intent"] in ("attend", "decline", "unable") and r["activity"] in ACTIVITIES,
            "invalid requested activity",
        )
        check_integer("requested minutes", r["minutes"], 1)
        check_integer("expense", r["expense"])
        if "milestone" in r:
            key = (person, label(r["milestone"], "milestone"))
            require(key not in milestones, "duplicate participant milestone")
            milestones.add(key)
        requests.append(dict(r, person=person, ready=ready, last=last))
    return days, spells, sorted(requests, key=lambda r: (r["ready"], r["id"]))


def advice_population(data, access):
    return {
        person
        for person, facts in data["people"].items()
        if access == "universal" or facts["household"] is not None
    }


def schedule(data, service, s):
    days, spells, requests = service
    admitted = advice_population(data, s["access"])
    rows = {}
    for r in requests:
        p = data["people"][r["person"]]
        result = "queued"
        if r["person"] not in admitted:
            result = "outside advice access"
        elif r["intent"] == "decline":
            result = "declined"
        rows[r["id"]] = dict(
            request=r["id"],
            person=r["person"],
            spell=r["spell"],
            eligible_from=r["from"],
            activity=r["activity"],
            minutes_requested=r["minutes"],
            result=result,
            accessible_required=p["accessible"],
            access_barrier=p.get("access_barrier"),
            admitted_to_queue=result == "queued",
            booked_date=None,
            wait_days=None,
            completed_minutes=0,
        )
    daily = []
    for day in days:
        slots = s["staff"] * s["slots_per_staff_day"]
        accessible = min(slots, s["accessible_slots_day"])
        ordinary = slots - accessible
        booked_people = set()
        for r in requests:
            row = rows[r["id"]]
            if (
                row["result"] != "queued"
                or not r["ready"] <= day <= r["last"]
                or r["person"] in booked_people
                or r["minutes"] > s["slot_minutes"]
            ):
                continue
            if not row["accessible_required"] and ordinary:
                ordinary -= 1
            elif accessible:
                accessible -= 1
            else:
                continue
            booked_people.add(r["person"])
            completed = r["intent"] == "attend"
            row.update(
                result="completed" if completed else "unable",
                booked_date=day,
                wait_days=(day - r["ready"]).days,
                completed_minutes=r["minutes"] if completed else 0,
            )
        daily.append(
            dict(
                day=day,
                provider=s["provider"],
                staff=s["staff"],
                active_spells=sum(p in admitted and a <= day <= b for p, a, b in spells.values()),
                offered=slots,
                accessible_offered=min(slots, s["accessible_slots_day"]),
                booked=len(booked_people),
                idle=ordinary + accessible,
            )
        )
    for r in requests:
        row = rows[r["id"]]
        if row["result"] == "queued":
            row["wait_days"] = (r["last"] - r["ready"]).days
            row["result"] = "unmet by spell end"
    return list(rows.values()), daily


def earned(appointments, requests, people, s):
    """Cumulative rounding across modules; session and cash limits apply once per person/AP."""
    minutes, paid = Counter(), Counter()
    once = set()
    out = []
    qualifying = FLEX | ({"community"} if s["include_community"] else set())
    for row in sorted(
        (r for r in appointments if r["result"] == "completed"),
        key=lambda r: (r["booked_date"], r["request"]),
    ):
        person, activity = row["person"], row["activity"]
        request = requests[row["request"]]
        if not people[person]["pay_eligible"]:
            continue
        mode = s["mechanism"]
        lines = []
        if mode == "C4a" and activity in qualifying:
            duration = s["session_minutes"]
            unit_minutes = row["completed_minutes"]
            if not s["modular"]:
                unit_minutes = duration if unit_minutes >= duration else 0
            minutes[person] += unit_minutes
            capped = min(minutes[person], duration * s["session_limit"])
            target = min(s["ap_cap"], (capped * s["session_rate"] + duration // 2) // duration)
            lines.append(("session reward", target - paid[person]))
        if mode == "C1":
            lines.append(("attendance allowance", s["monthly_flat"]))
        if mode in ("C2", "C3") and activity == "accredited":
            lines.append(("training allowance", s["training_stipend"]))
            if "milestone" in request:
                lines.append(("milestone " + request["milestone"], s["training_bonus"]))
        if mode == "C3" and activity == "plan":
            lines.append(("onboarding", s["onboarding"]))
        if mode in ("C4b", "C4d") and activity in qualifying:
            lines.append(("modular allowance", s["flex_monthly"]))
        if mode in ("C4c", "C4d") and activity in qualifying and "milestone" in request:
            lines.append(("milestone " + request["milestone"], s["flex_bonus"]))
        for purpose, amount in lines:
            key = (person, purpose)
            if purpose != "session reward" and key in once:
                continue
            once.add(key)
            if amount:
                out.append((row, purpose, amount))
                paid[person] += amount
    return out
